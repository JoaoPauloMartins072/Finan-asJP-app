"""Gera o bloco de Secrets para colar no Streamlit Cloud (não commita o resultado)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TSV = ROOT / "dados" / "09-PLANILHA-PARCELAS-EXCEL.tsv"
GASTOS = Path(__file__).resolve().parent / "gastos.csv"
OUT = Path(__file__).resolve().parent / "secrets_para_colar.toml"


def _toml_multiline(key: str, text: str) -> str:
    # Triple-quote TOML string
    safe = text.replace("\r\n", "\n").replace("\\", "\\\\")
    return f'{key} = """\n{safe}\n"""\n'


def main() -> None:
    pwd = "troque-esta-senha"
    parts = [
        f'APP_PASSWORD = "{pwd}"\n',
        "# Opcional — agent:\n",
        '# GEMINI_API_KEY = ""\n',
        "\n",
    ]
    if TSV.exists():
        parts.append(_toml_multiline("PARCELAS_TSV", TSV.read_text(encoding="utf-8")))
    if GASTOS.exists():
        parts.append(_toml_multiline("GASTOS_CSV", GASTOS.read_text(encoding="utf-8")))
    OUT.write_text("".join(parts), encoding="utf-8")
    print(f"OK: {OUT}")
    print("Cole o conteúdo desse arquivo em Streamlit Cloud → Settings → Secrets")
    print("E troque APP_PASSWORD antes.")


if __name__ == "__main__":
    main()
