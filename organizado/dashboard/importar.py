"""Importa 09-PLANILHA-PARCELAS-EXCEL.tsv → financas.db (SQLite)."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
ORGANIZADO = BASE.parent
TSV = ORGANIZADO / "dados" / "09-PLANILHA-PARCELAS-EXCEL.tsv"
DB = BASE / "financas.db"
GASTOS_CSV = BASE / "gastos.csv"

COLS = [
    "divida", "subitem", "moeda", "vencimento", "dia",
    "valor", "parcela", "status", "responsavel", "notas",
]


def aplicar_secrets_dados() -> list[str]:
    """No Streamlit Cloud: grava TSV/CSV vindos dos Secrets (repo público sem dados)."""
    aplicados: list[str] = []
    try:
        import streamlit as st

        secrets = st.secrets
    except Exception:
        return aplicados

    def _get(key: str) -> str | None:
        try:
            val = secrets.get(key, None)
        except Exception:
            return None
        if val is None:
            return None
        text = str(val).strip()
        return text or None

    parcelas = _get("PARCELAS_TSV")
    if parcelas:
        TSV.parent.mkdir(parents=True, exist_ok=True)
        TSV.write_text(parcelas.replace("\r\n", "\n"), encoding="utf-8")
        aplicados.append("PARCELAS_TSV")

    gastos = _get("GASTOS_CSV")
    if gastos:
        GASTOS_CSV.write_text(gastos.replace("\r\n", "\n"), encoding="utf-8")
        aplicados.append("GASTOS_CSV")

    return aplicados


def parse_date(s: str) -> str | None:
    s = (s or "").strip()
    if not s or s == "===":
        return None
    try:
        return datetime.strptime(s, "%d/%m/%Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def load_tsv() -> pd.DataFrame:
    rows = []
    with open(TSV, encoding="utf-8") as f:
        header = f.readline()  # skip header
        for line in f:
            parts = line.rstrip("\n").split("\t")
            while len(parts) < 10:
                parts.append("")
            rows.append(parts[:10])

    df = pd.DataFrame(rows, columns=COLS)
    df = df[~df["divida"].str.startswith("===", na=False)].copy()

    # Corrigir linhas resumo onde data caiu na coluna Dia
    mask = df["vencimento"].eq("") & df["dia"].astype(str).str.contains("/", na=False)
    df.loc[mask, "vencimento"] = df.loc[mask, "dia"].astype(str)
    df.loc[mask, "dia"] = ""

    df["vencimento"] = df["vencimento"].apply(parse_date)
    df["dia"] = pd.to_numeric(df["dia"], errors="coerce")
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    df["moeda"] = df["moeda"].str.strip().replace({"R$": "BRL", "EUR": "EUR", "€": "EUR"})
    for c in ("divida", "subitem", "parcela", "status", "responsavel", "notas"):
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["is_resumo"] = df["subitem"].str.contains(
        "Saldo|Total saldo|Próxima parcela|Dívida confirmada", case=False, na=False
    ).astype(int)
    # Evitar duplicar totais no resumo (Alan Total / Wendy duplicado)
    df.loc[
        (df["divida"] == "Alan") & df["subitem"].str.contains("Total", case=False, na=False),
        "is_resumo",
    ] = 0
    df.loc[
        (df["divida"] == "Wendy") & df["subitem"].str.contains("Dívida confirmada", case=False, na=False),
        "is_resumo",
    ] = 0
    return df


def create_views(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        DROP VIEW IF EXISTS v_pendentes;
        DROP VIEW IF EXISTS v_por_mes;
        DROP VIEW IF EXISTS v_saldos;
        DROP VIEW IF EXISTS v_proximos_30;

        CREATE VIEW v_saldos AS
        SELECT divida, subitem, moeda, valor, status, notas
        FROM parcelas WHERE is_resumo = 1;

        CREATE VIEW v_pendentes AS
        SELECT * FROM parcelas
        WHERE is_resumo = 0
          AND status IN ('Pendente', 'Vencida', 'Suspenso', 'Programado', 'Em dia');

        CREATE VIEW v_por_mes AS
        SELECT strftime('%Y-%m', vencimento) AS mes,
               moeda,
               divida,
               SUM(valor) AS total,
               COUNT(*) AS qtd
        FROM parcelas
        WHERE is_resumo = 0
          AND vencimento IS NOT NULL
          AND status IN ('Pendente', 'Vencida', 'Programado', 'Suspenso')
          AND subitem NOT LIKE '%Fatura total%'
        GROUP BY mes, moeda, divida;

        CREATE VIEW v_proximos_30 AS
        SELECT *
        FROM parcelas
        WHERE is_resumo = 0
          AND vencimento IS NOT NULL
          AND date(vencimento) <= date('now', '+30 days')
          AND date(vencimento) >= date('now', '-7 days')
          AND status IN ('Pendente', 'Vencida', 'Programado')
        ORDER BY vencimento;
    """)


def importar() -> Path:
    if not TSV.exists():
        raise FileNotFoundError(f"TSV não encontrado: {TSV}")

    df = load_tsv()
    conn = sqlite3.connect(DB)
    df.to_sql("parcelas", conn, if_exists="replace", index=False)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_parcelas_venc ON parcelas(vencimento)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_parcelas_status ON parcelas(status)"
    )
    create_views(conn)
    conn.commit()
    conn.close()
    return DB


if __name__ == "__main__":
    path = importar()
    print(f"OK: {path} ({path.stat().st_size} bytes)")
