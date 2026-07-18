"""Dashboard financeiro local — Streamlit + SQLite."""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from importar import DB, TSV, aplicar_secrets_dados, importar
from renda import (
    EUR_BRL_PADRAO,
    HORAS_QUINZENA,
    IMPOSTO_PCT,
    RATE_HORA,
    resumo,
)
from agent_inbox import INBOX, list_jobs, processar_job, save_upload


GASTOS_CSV = Path(__file__).resolve().parent / "gastos.csv"


def _senha_configurada() -> str | None:
    """Senha em st.secrets ou variável de ambiente. None = modo local sem trava."""
    try:
        pwd = st.secrets.get("APP_PASSWORD", None)
        if pwd:
            return str(pwd)
    except Exception:
        pass
    import os
    return os.environ.get("APP_PASSWORD") or None


def gate_acesso() -> bool:
    """Bloqueia a app se APP_PASSWORD estiver definida (deploy / celular)."""
    esperada = _senha_configurada()
    if not esperada:
        return True
    if st.session_state.get("autenticado"):
        return True

    st.markdown("## Finanças JP")
    st.caption("Acesso pessoal — digite a senha para continuar.")
    with st.form("login_form"):
        senha = st.text_input("Senha", type="password")
        ok = st.form_submit_button("Entrar", type="primary", use_container_width=True)
    if ok:
        if senha == esperada:
            st.session_state.autenticado = True
            st.rerun()
        st.error("Senha incorreta.")
    st.stop()
    return False


def carregar_gastos() -> pd.DataFrame:
    if not GASTOS_CSV.exists():
        return pd.DataFrame(columns=["item", "categoria", "moeda", "valor", "ativo", "notas"])
    df = pd.read_csv(GASTOS_CSV)
    df["ativo"] = df["ativo"].astype(int)
    return df


def total_vida_eur(df: pd.DataFrame) -> float:
    m = (df["categoria"] == "vida") & (df["ativo"] == 1) & (df["moeda"] == "EUR")
    return float(df.loc[m, "valor"].sum()) if m.any() else 0.0


def compromisso_dividas_mes(
    mes_id: str,
    fx: float,
    aib_saldo: float,
) -> tuple[float, float, dict]:
    """Retorna (dívidas € no mês, aib_saldo_após, detalhe). Sem custo de vida."""
    alan_2k = 2000.0 if mes_id in ("2026-08", "2026-09", "2026-10") else 0.0
    alan_3290 = 3290.0 if "2026-08" <= mes_id <= "2027-01" else 0.0
    card = 1106.81 if "2026-08" <= mes_id <= "2026-12" else 0.0
    cg_v = 410.45 if mes_id in ("2026-07", "2026-08") else 0.0
    fort_m = 796.84 if mes_id >= "2026-07" else 0.0
    ferreira = 600.0 if "2026-07" <= mes_id <= "2026-12" else 0.0
    aib_mes = min(4 * 65.87, max(0.0, aib_saldo)) if mes_id >= "2026-07" else 0.0
    aib_apos = max(0.0, aib_saldo - aib_mes) if mes_id >= "2026-07" else aib_saldo

    brl_total = alan_2k + alan_3290 + card + cg_v + fort_m
    eur_dividas = round(ferreira + aib_mes + brl_to_eur(brl_total, fx), 2)
    detalhe = {
        "Alan R$": alan_2k + alan_3290,
        "Cartão R$": card,
        "CG R$": cg_v,
        "FORT R$": fort_m,
        "Ferreira €": ferreira,
        "AIB €": round(aib_mes, 2),
        "BRL→€": brl_to_eur(brl_total, fx),
    }
    return eur_dividas, aib_apos, detalhe


st.set_page_config(
    page_title="Finanças JP",
    page_icon="💰",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Cloud: dados sensíveis vêm dos Secrets (repo público sem extratos/evidências)
aplicar_secrets_dados()

gate_acesso()

HOJE = date.today().isoformat()


def fmt(val: float, moeda: str) -> str:
    if pd.isna(val):
        return "—"
    sym = "R$" if moeda == "BRL" else "€"
    return f"{sym} {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def brl_to_eur(valor_brl: float, fx: float) -> float:
    return round(valor_brl / fx, 2) if fx else 0.0


def ensure_db() -> None:
    if not DB.exists() or (TSV.exists() and TSV.stat().st_mtime > DB.stat().st_mtime):
        importar()


@st.cache_data(ttl=30)
def query(sql: str) -> pd.DataFrame:
    ensure_db()
    with sqlite3.connect(DB) as conn:
        return pd.read_sql_query(sql, conn)


ensure_db()
gastos_df = carregar_gastos()
vida_default = total_vida_eur(gastos_df)

# --- Sidebar ---
with st.sidebar:
    st.title("Finanças JP")
    st.caption("Streamlit + SQLite · 100% local")
    if st.button("Atualizar dados do TSV", use_container_width=True):
        importar()
        st.cache_data.clear()
        st.rerun()
    ocultar_original = st.checkbox("Ocultar Alan Original (histórico)", value=True)
    st.divider()
    st.markdown("**Renda (projeção)**")
    rate = st.number_input("Rate €/h", value=RATE_HORA, step=0.01, format="%.2f")
    imposto = st.slider("Imposto médio %", 0, 40, int(IMPOSTO_PCT * 100)) / 100
    fx = st.number_input("Câmbio R$ por €1", value=EUR_BRL_PADRAO, step=0.05, format="%.2f")
    gastos_mes_eur = st.number_input(
        "Gastos de vida €/mês",
        value=float(vida_default) if vida_default else 1085.0,
        step=10.0,
        help="Aluguel+mercado+contas+academia+celular (planilha). Dívidas entram à parte.",
    )
    st.caption(f"Planilha vida = **€ {vida_default:,.2f}**/mês")
    st.divider()
    filtro_moeda = st.multiselect("Moeda", ["BRL", "EUR"], default=["BRL", "EUR"])
    dividas = query(
        "SELECT DISTINCT divida FROM parcelas WHERE is_resumo=0 ORDER BY divida"
    )["divida"].tolist()
    if ocultar_original:
        dividas = [d for d in dividas if "Original" not in d]
    filtro_divida = st.multiselect("Dívida", options=dividas)
    filtro_status = st.multiselect(
        "Status",
        ["Vencida", "Pendente", "Programado", "Suspenso", "Pago", "Em dia", "Cancelado"],
        default=["Vencida", "Pendente", "Programado", "Suspenso"],
    )

renda = resumo(rate=rate, imposto=imposto)

saldos = query("""
    SELECT divida, subitem, moeda, valor, status, notas
    FROM v_saldos
    WHERE subitem NOT LIKE 'Dívida confirmada%'
      AND NOT (divida = 'Alan' AND subitem LIKE 'Total%')
    ORDER BY moeda, divida
""")

tab_painel, tab_proj, tab_salario, tab_agent = st.tabs([
    "Painel de dívidas",
    "Projeção · renda e pagamentos",
    "Quando cair o salário",
    "Atualizar · Agent",
])

# =============================================================================
# ABA 1 — PAINEL
# =============================================================================
with tab_painel:
    st.markdown("## Painel financeiro")
    st.caption(f"Hoje: {date.today().strftime('%d/%m/%Y')} · Fonte: `{TSV.name}`")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("### Urgente")
        urgente = query(f"""
            SELECT divida, subitem, moeda, valor, vencimento, status, notas
            FROM parcelas
            WHERE is_resumo = 0 AND status = 'Vencida'
              AND (subitem LIKE 'Fatura total%' OR subitem LIKE 'Parcela%')
            ORDER BY vencimento LIMIT 8
        """)
        if urgente.empty:
            st.success("Nada marcado como vencido")
        else:
            for _, r in urgente.iterrows():
                st.error(
                    f"**{r['divida']}** — {fmt(r['valor'], r['moeda'])} · {r['vencimento']}"
                )

    with c2:
        st.markdown("### Próximos 45 dias")
        prox = query(f"""
            SELECT divida, moeda, valor, vencimento, status, subitem
            FROM parcelas
            WHERE is_resumo = 0 AND vencimento IS NOT NULL
              AND date(vencimento) BETWEEN date('{HOJE}') AND date('{HOJE}', '+45 days')
              AND status IN ('Pendente','Programado','Vencida')
              AND (subitem LIKE 'Parcela%' OR subitem LIKE 'Fatura total%'
                   OR subitem LIKE 'Parcela mensal%' OR subitem LIKE 'Parcela semanal%')
              AND divida NOT LIKE 'Alan Original%'
            ORDER BY vencimento LIMIT 8
        """)
        if prox.empty:
            st.info("Nenhuma parcela nos próximos 45 dias")
        else:
            for _, r in prox.iterrows():
                st.warning(
                    f"**{r['divida'][:22]}** · {fmt(r['valor'], r['moeda'])} · {r['vencimento']}"
                )

    with c3:
        st.markdown("### Em dia / OK")
        ok = query("""
            SELECT divida, subitem, notas, status FROM v_saldos
            WHERE status IN ('Em dia', '2027') OR divida = 'Lote FORT'
            ORDER BY divida
        """)
        for _, r in ok.iterrows():
            st.success(f"**{r['divida']}** — {r.get('notas') or r['subitem']}")

    st.divider()
    st.markdown("### Quanto você deve agora")
    st.caption("Não some R$ com €. FORT = recorrente. Wendy = 2027.")

    DIVIDAS_BRL = {"Cartão Nubank", "Alan 2100", "Alan 3290", "Nubank CG PJ"}
    RECORRENTE_BRL = {"Lote FORT"}
    DIVIDAS_EUR_2026 = {"AIB", "Ferreira Cidadania"}
    IGNORAR_2026 = {"Wendy"}

    def saldos_filtro(nomes: set) -> pd.DataFrame:
        return saldos[saldos["divida"].isin(nomes)].copy()

    brl_div = saldos_filtro(DIVIDAS_BRL)
    eur_2026 = saldos_filtro(DIVIDAS_EUR_2026)
    fort = saldos_filtro(RECORRENTE_BRL)
    wendy = saldos_filtro(IGNORAR_2026)

    total_brl = brl_div["valor"].sum() if not brl_div.empty else 0.0
    total_eur = eur_2026["valor"].sum() if not eur_2026.empty else 0.0
    fort_val = float(fort["valor"].iloc[0]) if not fort.empty else 796.84
    wendy_val = float(wendy["valor"].iloc[0]) if not wendy.empty else 5000.0
    alan_total = float(
        brl_div.loc[brl_div["divida"].isin(["Alan 2100", "Alan 3290"]), "valor"].sum()
    )

    t1, t2, t3, t4 = st.columns(4)
    with t1:
        st.metric("Dívidas em R$ (ativas)", fmt(total_brl, "BRL"))
    with t2:
        st.metric("Dívidas em € (2026)", fmt(total_eur, "EUR"))
    with t3:
        st.metric("Alan (provisório)", fmt(alan_total, "BRL"), "R$ 2.000 + R$ 3.290/mês")
    with t4:
        st.metric("Wendy (2027)", fmt(wendy_val, "EUR"), "fora do plano 2026")

    col_brl, col_eur = st.columns(2)
    with col_brl:
        st.markdown("#### Em reais (R$)")
        st.markdown(f"**Total a quitar:** {fmt(total_brl, 'BRL')}")
        linhas_brl = []
        for nome, o_que, quando in [
            ("Cartão Nubank", "Cartão — resto ago–dez (jul paga)", "Quita dez/2026"),
            ("Alan 2100", "Empréstimo R$ 21.000 — R$ 2.000/mês", "Retoma ago/2026"),
            ("Alan 3290", "Parcelas R$ 3.290/mês", "Retoma ago/2026"),
            ("Nubank CG PJ", "Capital de giro PJ", "Quita ago/2026"),
        ]:
            row = brl_div[brl_div["divida"] == nome]
            if row.empty:
                continue
            linhas_brl.append({
                "O quê": o_que,
                "Deve": fmt(float(row.iloc[0]["valor"]), "BRL"),
                "Quando quita": quando,
            })
        if linhas_brl:
            st.dataframe(pd.DataFrame(linhas_brl), hide_index=True, use_container_width=True)
        st.info(f"**Lote FORT** — fora do total. Próxima **{fmt(fort_val, 'BRL')}**/mês.")

    with col_eur:
        st.markdown("#### Em euros (€)")
        st.markdown(f"**Total a quitar em 2026:** {fmt(total_eur, 'EUR')}")
        linhas_eur = []
        for nome, o_que, quando in [
            ("Ferreira Cidadania", "Cidadania — € 600/mês", "6 parcelas · dez/2026"),
            ("AIB", "Irlanda — € 65,87/semana", "~20 sem · ~dez/2026"),
        ]:
            row = eur_2026[eur_2026["divida"] == nome]
            if row.empty:
                continue
            linhas_eur.append({
                "O quê": o_que,
                "Deve": fmt(float(row.iloc[0]["valor"]), "EUR"),
                "Quando quita": quando,
            })
        if linhas_eur:
            st.dataframe(pd.DataFrame(linhas_eur), hide_index=True, use_container_width=True)
        st.warning(f"**Wendy** — {fmt(wendy_val, 'EUR')} só em **2027**.")

    st.success(
        f"Hoje: **{fmt(total_brl, 'BRL')}** ativos BR + **{fmt(total_eur, 'EUR')}** Europa 2026. "
        f"Wendy ({fmt(wendy_val, 'EUR')}) no ano que vem."
    )

    st.divider()
    st.markdown("### Compromisso mensal (parcelas)")
    mensal = query("""
        SELECT strftime('%Y-%m', vencimento) AS mes, moeda, SUM(valor) AS total
        FROM parcelas
        WHERE is_resumo = 0 AND vencimento >= '2026-07-01'
          AND status IN ('Pendente','Vencida','Programado','Suspenso')
          AND subitem NOT LIKE '%Renegociação%'
          AND subitem NOT LIKE '%Pix no Crédito%'
          AND NOT (divida = 'Cartão Nubank' AND subitem NOT LIKE 'Fatura total%')
          AND divida NOT LIKE 'Alan Original%'
        GROUP BY mes, moeda ORDER BY mes, moeda
    """)
    if not mensal.empty:
        g1, g2 = st.tabs(["Gráfico", "Tabela"])
        with g1:
            fig = px.bar(
                mensal, x="mes", y="total", color="moeda", barmode="group",
                color_discrete_map={"BRL": "#3b82f6", "EUR": "#f59e0b"},
            )
            fig.update_layout(height=360)
            st.plotly_chart(fig, use_container_width=True)
        with g2:
            st.dataframe(
                mensal.pivot(index="mes", columns="moeda", values="total").fillna(0),
                use_container_width=True,
            )

    st.divider()
    st.markdown("### Todas as parcelas")
    df_all = query("""
        SELECT divida, subitem, moeda, vencimento, dia, valor, parcela,
               status, responsavel, notas
        FROM parcelas WHERE is_resumo = 0 ORDER BY vencimento, divida
    """)
    if ocultar_original:
        df_all = df_all[~df_all["divida"].str.contains("Original", na=False)]
    if filtro_moeda:
        df_all = df_all[df_all["moeda"].isin(filtro_moeda)]
    if filtro_divida:
        df_all = df_all[df_all["divida"].isin(filtro_divida)]
    if filtro_status:
        df_all = df_all[df_all["status"].isin(filtro_status)]
    st.dataframe(df_all, use_container_width=True, hide_index=True)

# =============================================================================
# ABA 2 — PROJEÇÃO
# =============================================================================
with tab_proj:
    st.markdown("## Projeção · renda × dívidas × gastos")
    st.caption(
        "Payslip Bidvest: rate **€ 15,41/h** · quinzenal · escala 3d/4d × 12h = **84 h**/quinzena. "
        "Imposto projetado **12%** (payslip atual estava em Emergency Tax — não use aquele nett)."
    )

    # Dívidas do mês atual (vida fica separada — sem Tio/AIB/Ferreira/Giro/Lote)
    mes_ref = date.today().strftime("%Y-%m")
    meses_pt = ["jan", "fev", "mar", "abr", "mai", "jun",
                "jul", "ago", "set", "out", "nov", "dez"]
    label_mes = f"{meses_pt[date.today().month - 1]}/{date.today().strftime('%y')}"

    aib_ini = float(
        saldos.loc[saldos["divida"] == "AIB", "valor"].iloc[0]
    ) if (not saldos.empty and not saldos[saldos["divida"] == "AIB"].empty) else 1334.85
    aib_cursor = aib_ini
    for m in [p.strftime("%Y-%m") for p in pd.period_range("2026-07", mes_ref, freq="M")]:
        if m >= mes_ref:
            break
        _, aib_cursor, _ = compromisso_dividas_mes(m, fx, aib_cursor)
    gastos_dividas_eur, _, det_div = compromisso_dividas_mes(mes_ref, fx, aib_cursor)
    gastos_totais_eur = round(gastos_mes_eur + gastos_dividas_eur, 2)

    r1, r2, r3 = st.columns(3)
    with r1:
        st.metric("Líquido / quinzena", fmt(renda["liquido_quinzena"], "EUR"),
                  f"Bruto {fmt(renda['bruto_quinzena'], 'EUR')}")
    with r2:
        st.metric("Líquido / semana", fmt(renda["liquido_semana"], "EUR"))
    with r3:
        st.metric("Líquido / mês", fmt(renda["liquido_mes"], "EUR"),
                  f"{HORAS_QUINZENA}h × 26 payslips ÷ 12")

    v1, v2, v3 = st.columns(3)
    with v1:
        st.metric("Gastos de vida / mês", fmt(gastos_mes_eur, "EUR"),
                  "Só aluguel+casa+mercado+… (sem dívidas)")
    with v2:
        st.metric("Gastos de dívidas / mês", fmt(gastos_dividas_eur, "EUR"),
                  f"Compromisso {label_mes}")
    with v3:
        st.metric("Gastos mensais totais", fmt(gastos_totais_eur, "EUR"),
                  f"Vida + dívidas · {label_mes}")

    st.caption(
        f"Dívidas {label_mes}: Alan R$ {det_div['Alan R$']:,.0f} · "
        f"Cartão R$ {det_div['Cartão R$']:,.0f} · CG R$ {det_div['CG R$']:,.0f} · "
        f"FORT R$ {det_div['FORT R$']:,.0f} · Ferreira € {det_div['Ferreira €']:,.0f} · "
        f"AIB € {det_div['AIB €']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    )

    st.markdown(
        f"Escala: semana A **{renda['horas_semana_a']}h** (3×12) · "
        f"semana B **{renda['horas_semana_b']}h** (4×12) · rate **€ {rate:.2f}/h** · "
        f"câmbio **R$ {fx:.2f}/€**"
    )

    # --- Gastos da planilha ---
    st.divider()
    st.markdown("### Gastos de vida (sua planilha)")
    vida = gastos_df[(gastos_df["categoria"] == "vida") & (gastos_df["ativo"] == 1)]
    if not vida.empty:
        st.dataframe(
            vida[["item", "valor"]].rename(columns={"item": "Item", "valor": "€/mês"}),
            hide_index=True,
            use_container_width=True,
        )
        st.caption(
            f"**Total vida: € {vida_default:,.2f}** · "
            "Tio/AIB/Ferreira/Giro/Lote **não** entram aqui (são dívidas na tabela abaixo)."
        )
    st.warning(
        "Na planilha, **Tio € 333 / € 548** e **Giro1 € 68** estão desatualizados. "
        "Usamos manuscrito (**R$ 2.000 + R$ 3.290**) e CG **R$ 410,45**. "
        "**Giro2** riscado = ignorado. **Lote** = R$ 796,84."
    )

    st.divider()
    st.markdown("### Compromisso mensal de dívidas (em €)")
    st.caption(f"Câmbio usado: **R$ {fx:.2f} = € 1**. Ajuste na barra lateral.")

    linhas = []
    aib_saldo = aib_ini
    for mes_id, label in [
        ("2026-07", "Jul/26*"),
        ("2026-08", "Ago/26"),
        ("2026-09", "Set/26"),
        ("2026-10", "Out/26"),
        ("2026-11", "Nov/26"),
        ("2026-12", "Dez/26"),
        ("2027-01", "Jan/27"),
    ]:
        eur_dividas, aib_saldo, d = compromisso_dividas_mes(mes_id, fx, aib_saldo)
        renda_mes = renda["liquido_mes"]
        sobra = round(renda_mes - eur_dividas - gastos_mes_eur, 2)
        linhas.append({
            "Mês": label,
            "Renda líquida €": renda_mes,
            "Alan R$": d["Alan R$"],
            "Cartão R$": d["Cartão R$"],
            "CG R$": d["CG R$"],
            "FORT R$": d["FORT R$"],
            "Ferreira €": d["Ferreira €"],
            "AIB €": d["AIB €"],
            "Dívidas total €": eur_dividas,
            "Gastos vida €": gastos_mes_eur,
            "Gastos totais €": round(eur_dividas + gastos_mes_eur, 2),
            "Sobra €": sobra,
        })

    proj = pd.DataFrame(linhas)
    st.dataframe(
        proj.style.format({
            "Renda líquida €": "€ {:.2f}",
            "Alan R$": "R$ {:.2f}",
            "Cartão R$": "R$ {:.2f}",
            "CG R$": "R$ {:.2f}",
            "FORT R$": "R$ {:.2f}",
            "Ferreira €": "€ {:.2f}",
            "AIB €": "€ {:.2f}",
            "Dívidas total €": "€ {:.2f}",
            "Gastos vida €": "€ {:.2f}",
            "Gastos totais €": "€ {:.2f}",
            "Sobra €": "€ {:.2f}",
        }),
        hide_index=True,
        use_container_width=True,
    )
    st.caption("*Jul/26: cartão já pago · Alan ainda suspenso · Ferreira € 600 em 24/07 · CG + FORT + AIB.")

    # Gráfico renda vs obrigações
    fig2 = px.bar(
        proj,
        x="Mês",
        y=["Renda líquida €", "Dívidas total €", "Gastos vida €"],
        barmode="group",
        title="Renda líquida vs dívidas vs gastos de vida (tudo em €)",
        color_discrete_sequence=["#22c55e", "#ef4444", "#94a3b8"],
    )
    fig2.update_layout(height=400, legend_title="")
    st.plotly_chart(fig2, use_container_width=True)

    # Prioridade de pagamento sugerida
    st.markdown("### Ordem sugerida de pagamento (quando o dinheiro cair)")
    st.markdown("""
1. **AIB** € 65,87/semana — automático / prioridade (Irlanda)  
2. **Ferreira** € 600 — datas verdes da planilha  
3. **Cartão Nubank** — fatura dia ~13  
4. **Nubank CG** — até ago/26 (quase quitado)  
5. **Lote FORT** — ~dia 12  
6. **Alan** — retoma **ago/26**: dia 15 (R$ 2.000) + dia 25 (R$ 3.290)  
7. **Gastos do mês** — o que sobrar (lista chega depois)  
""")

    # Alerta de aperto
    ago = proj[proj["Mês"] == "Ago/26"]
    if not ago.empty and ago.iloc[0]["Sobra €"] < 0:
        st.error(
            f"Em **ago/26** a sobra fica **{fmt(ago.iloc[0]['Sobra €'], 'EUR')}** "
            f"com câmbio {fx:.2f} e gastos € {gastos_mes_eur:.0f}. "
            "Alan (R$ 5.290) aperta o caixa — vale negociar valor/prazo com o tio ou adiantar horas."
        )
    elif not ago.empty:
        st.success(
            f"Em **ago/26** sobra estimada **{fmt(ago.iloc[0]['Sobra €'], 'EUR')}** "
            f"depois das dívidas (e gastos € {gastos_mes_eur:.0f})."
        )

    st.info(
        "Gastos de vida vindos de `gastos.csv` / planilha. "
        "Se mudar valores, edite o CSV ou me mande uma nova foto."
    )
    st.caption(f"Fontes: payslip Bidvest · `11-GASTOS-MENSAIS.md` · `10-RENDA-BIDVEST.md`")

# =============================================================================
# ABA 3 — QUANDO CAIR O SALÁRIO
# =============================================================================
with tab_salario:
    st.markdown("## Quando cair o salário · o que fazer")
    st.caption(
        "Salário **quinzenal** (a cada ~15 dias). "
        "Regra: **separar a grana no mesmo dia** → pagar no vencimento. "
        "Aluguel + contas da casa = **média mensal** (dia 1)."
    )

    liquido_q = float(renda["liquido_quinzena"])
    fat = 12 / 26  # parcela de um custo mensal em cada salário

    meses_pt_s = ["jan", "fev", "mar", "abr", "mai", "jun",
                  "jul", "ago", "set", "out", "nov", "dez"]
    label_mes_s = f"{meses_pt_s[date.today().month - 1]}/{date.today().strftime('%y')}"
    mes_ref_s = date.today().strftime("%Y-%m")

    aib_ini_s = float(
        saldos.loc[saldos["divida"] == "AIB", "valor"].iloc[0]
    ) if (not saldos.empty and not saldos[saldos["divida"] == "AIB"].empty) else 1334.85
    aib_c = aib_ini_s
    for m in [p.strftime("%Y-%m") for p in pd.period_range("2026-07", mes_ref_s, freq="M")]:
        if m >= mes_ref_s:
            break
        _, aib_c, _ = compromisso_dividas_mes(m, fx, aib_c)
    _, _, det_mes = compromisso_dividas_mes(mes_ref_s, fx, aib_c)

    # Valores de vida (mensais) — aluguel e contas já como média mensal
    vida_map = {
        r["item"]: float(r["valor"])
        for _, r in gastos_df[
            (gastos_df["categoria"] == "vida") & (gastos_df["ativo"] == 1)
        ].iterrows()
    }
    aluguel_m = vida_map.get("Aluguel", 750.0)
    mercado_m = vida_map.get("Mercado", 200.0)
    contas_m = vida_map.get("Contas casa", 80.0)  # média mensal (ignora ciclo 2 meses)
    academia_m = vida_map.get("Academia", 40.0)
    celular_m = vida_map.get("Celular", 15.0)

    # Por salário (quinzena)
    env_aluguel = round(aluguel_m * fat, 2)
    env_contas = round(contas_m * fat, 2)
    env_mercado = round(mercado_m * fat, 2)  # = 2 semanas de mercado
    env_academia = round(academia_m * fat, 2)
    env_celular = round(celular_m * fat, 2)
    env_vida = round(
        env_aluguel + env_contas + env_mercado + env_academia + env_celular, 2
    )
    mercado_semana = round(mercado_m * 12 / 52, 2)  # ~€46/semana

    aib_2sem = round(min(2 * 65.87, aib_ini_s), 2)
    outras_div_mes = (
        brl_to_eur(
            det_mes["Alan R$"] + det_mes["Cartão R$"] + det_mes["CG R$"] + det_mes["FORT R$"],
            fx,
        )
        + det_mes["Ferreira €"]
    )
    env_dividas = round(outras_div_mes * fat + aib_2sem, 2)
    sobra_q = round(liquido_q - env_vida - env_dividas, 2)

    m1, m2, m3, m4 = st.columns(4)
    with m1:
        st.metric("Cai na conta", fmt(liquido_q, "EUR"), "líquido / quinzena")
    with m2:
        st.metric("Separar · vida", fmt(env_vida, "EUR"), "envelopes de casa")
    with m3:
        st.metric("Separar · dívidas", fmt(env_dividas, "EUR"), f"~{label_mes_s} / quinzena")
    with m4:
        st.metric("Sobra / folga", fmt(sobra_q, "EUR"), "só depois de separar tudo")

    if sobra_q < 0:
        st.error(
            f"Com o câmbio atual, a quinzena **não cobre** vida+dívidas "
            f"({fmt(sobra_q, 'EUR')}). Priorize AIB + aluguel + Ferreira; "
            "negocie Alan ou adie o que puder."
        )
    else:
        st.success(
            f"Depois de separar vida e dívidas, sobra **{fmt(sobra_q, 'EUR')}** "
            "nesta quinzena (reserva / imprevisto)."
        )

    st.divider()
    st.markdown("### 1) No dia que o salário cair — checklist")
    st.markdown(
        "Faça **nesta ordem**, no mesmo dia. "
        "A ideia é: o dinheiro some da conta corrente para os envelopes "
        "**antes** de sobrar tentação."
    )

    checklist = [
        ("①", "AIB (Irlanda)", aib_2sem,
         "Pagar **2 semanas** agora (ou deixar na conta se já debita automático). Prioridade #1."),
        ("②", "Envelope Aluguel", env_aluguel,
         f"Guardar. Paga **todo dia 1** (€ {aluguel_m:.0f}/mês). Se hoje for dia 1–3 e ainda não pagou, transferir o total do envelope."),
        ("③", "Envelope Contas casa", env_contas,
         f"Média mensal € {contas_m:.0f} (não use ciclo de 2 meses). Guardar e pagar **junto no dia 1** com o aluguel."),
        ("④", "Envelope Mercado", env_mercado,
         f"São **2 semanas** de compra. Gastar ~€ {mercado_semana:.0f} **por semana** (1 ida ao mercado)."),
        ("⑤", "Envelope Celular", env_celular,
         f"Guardar. Pagar **1× no mês** quando vencer (€ {celular_m:.0f})."),
        ("⑥", "Envelope Academia", env_academia,
         f"Guardar. Pagar **1× no mês** (€ {academia_m:.0f})."),
        ("⑦", "Dívidas BR + Ferreira", round(outras_div_mes * fat, 2),
         "Separar a fatia da quinzena (cartão, FORT, CG, Alan, Ferreira). Pagar nas datas de cada uma."),
        ("⑧", "Sobra / reserva", max(0.0, sobra_q),
         "Só o que sobrar depois de ①–⑦. Não mexer nos envelopes."),
    ]

    for num, nome, valor, nota in checklist:
        c_a, c_b = st.columns([1.2, 3.5])
        with c_a:
            st.markdown(f"**{num} {nome}**")
            st.markdown(f"### {fmt(valor, 'EUR')}")
        with c_b:
            st.info(nota)

    st.divider()
    st.markdown("### 2) Divisão visual deste salário")

    pie_df = pd.DataFrame([
        {"Destino": "Aluguel (→ dia 1)", "€": env_aluguel},
        {"Destino": "Contas casa (→ dia 1)", "€": env_contas},
        {"Destino": "Mercado (semanal)", "€": env_mercado},
        {"Destino": "Celular (mensal)", "€": env_celular},
        {"Destino": "Academia (mensal)", "€": env_academia},
        {"Destino": "Dívidas (quinzena)", "€": env_dividas},
        {"Destino": "Sobra / reserva", "€": max(0.0, sobra_q)},
    ])
    fig_pie = px.pie(
        pie_df, names="Destino", values="€",
        title=f"Para onde vai € {liquido_q:,.2f} deste salário",
        hole=0.35,
    )
    fig_pie.update_traces(textposition="inside", textinfo="label+value")
    fig_pie.update_layout(height=420, showlegend=True)
    st.plotly_chart(fig_pie, use_container_width=True)

    st.dataframe(
        pie_df.assign(**{
            "Valor": pie_df["€"].map(lambda v: fmt(v, "EUR")),
            "% do salário": (pie_df["€"] / liquido_q * 100).round(1).astype(str) + "%",
        })[["Destino", "Valor", "% do salário"]],
        hide_index=True,
        use_container_width=True,
    )

    st.divider()
    st.markdown("### 3) Calendário · quando pagar de verdade")
    st.caption(
        "Você **separa no dia do salário**. "
        "Paga só na data certa. Aluguel e contas da casa = **média mensal no dia 1**."
    )

    cal = pd.DataFrame([
        {
            "Quando": "Todo dia 1",
            "O quê": "Aluguel + contas da casa",
            "Quanto": f"€ {aluguel_m + contas_m:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "Como": "Usar o que guardou nos envelopes nas 2 quinzenas anteriores. Transferir no dia 1.",
        },
        {
            "Quando": "1× por semana",
            "O quê": "Mercado",
            "Quanto": f"€ {mercado_semana:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "Como": "Uma compra por semana. Teto do envelope quinzenal.",
        },
        {
            "Quando": "1× por mês",
            "O quê": "Celular",
            "Quanto": f"€ {celular_m:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "Como": "Separar em todo salário; pagar no vencimento da operadora.",
        },
        {
            "Quando": "1× por mês",
            "O quê": "Academia",
            "Quanto": f"€ {academia_m:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
            "Como": "Separar em todo salário; pagar no dia do débito.",
        },
        {
            "Quando": "Toda semana",
            "O quê": "AIB",
            "Quanto": "€ 65,87",
            "Como": "Prioridade Irlanda. No salário, já deixar 2 semanas separadas.",
        },
        {
            "Quando": "Datas da planilha",
            "O quê": "Ferreira / FORT / Cartão / Alan / CG",
            "Quanto": "ver aba Projeção",
            "Como": "Separar a fatia em cada salário; pagar no vencimento de cada dívida.",
        },
    ])
    st.dataframe(cal, hide_index=True, use_container_width=True)

    st.divider()
    st.markdown("### 4) Dois salários no mês · exemplo")
    st.markdown(
        f"""
Imagine o mês com **2 salários** (às vezes 3 — 26/ano).

| Envelope | Por salário | Em 2 salários ≈ mês |
|----------|-------------|---------------------|
| Aluguel | {fmt(env_aluguel, 'EUR')} | {fmt(aluguel_m, 'EUR')} → paga dia 1 |
| Contas casa (média) | {fmt(env_contas, 'EUR')} | {fmt(contas_m, 'EUR')} → paga dia 1 |
| Mercado | {fmt(env_mercado, 'EUR')} | {fmt(mercado_m, 'EUR')} → 1×/semana |
| Celular | {fmt(env_celular, 'EUR')} | {fmt(celular_m, 'EUR')} → 1×/mês |
| Academia | {fmt(env_academia, 'EUR')} | {fmt(academia_m, 'EUR')} → 1×/mês |
| **Vida total** | **{fmt(env_vida, 'EUR')}** | **{fmt(aluguel_m+contas_m+mercado_m+celular_m+academia_m, 'EUR')}** |

Quando o mês tiver **3 salários**, o 3º reforça aluguel/contas do próximo dia 1 e a reserva.
"""
    )

    st.warning(
        "**Dia 1:** se o envelope de aluguel+casa ainda não fechou € "
        f"{aluguel_m + contas_m:.0f}, complete com a sobra — "
        "não atrase aluguel. Contas da casa entram **como média mensal** "
        "(não espere o ciclo de 2 meses para separar)."
    )
    st.info(
        "Dívidas (Alan, cartão, FORT, Ferreira, AIB, CG) **nunca** entram nos envelopes de vida. "
        "Elas têm a própria linha no checklist (① e ⑦)."
    )
    st.caption(
        "Fórmula: custo mensal × 12 ÷ 26 = quanto separar em cada salário. "
        f"Hoje: vida {fmt(env_vida, 'EUR')} + dívidas {fmt(env_dividas, 'EUR')} "
        f"de um líquido {fmt(liquido_q, 'EUR')}."
    )


# =============================================================================
# ABA 4 — ATUALIZAR · AGENT (protótipo)
# =============================================================================
with tab_agent:
    st.markdown("## Atualizar arquivos · Agent AI")
    st.caption(
        "Protótipo: manda extrato/print + uma mensagem. "
        "Salva em `dashboard/inbox/` e, se tiver chave gratuita, o agent lê e responde. "
        "No deploy a gente decide fila/worker e onde guardar os arquivos."
    )

    with st.expander("Como funciona (e o que é grátis)", expanded=False):
        st.markdown(
            """
**Fluxo deste protótipo**
1. Você sobe PDF/imagem/CSV/ZIP e escreve o que quer (ex.: *“atualiza saldo AIB”*).
2. Tudo vai para uma pasta em `inbox/AAAAAMMDD-HHMMSS/`.
3. Se houver **Gemini** (melhor) ou **Groq**, o agent responde na hora.
4. Sem chave: fica em **fila** — arquivo salvo para processar depois.

**IA gratuita (pessoal)**
| Opção | Grátis? | Bom para |
|-------|---------|----------|
| **Google Gemini** (AI Studio) | sim, free tier generoso | prints, PDF, payslip — **recomendado** |
| **Groq** (Llama) | sim, free tier | texto/CSV rápido (não lê imagem bem aqui) |
| **Ollama** no PC | 100% local | privacidade; precisa de máquina boa |

Chave Gemini: [aistudio.google.com/apikey](https://aistudio.google.com/apikey)  
Chave Groq: [console.groq.com](https://console.groq.com)

**Subir o site depois (pessoal / barato)**
| Onde | Nota |
|------|------|
| **Streamlit Community Cloud** | grátis; liga GitHub; segredos para a API key |
| **Hugging Face Spaces** | grátis; bom para apps pessoais |
| **Render / Railway** | free tier limitado; ok para testar |

⚠️ Site pessoal com upload: use senha (Streamlit secrets) antes de expor na internet — extratos são dados sensíveis.
"""
        )

    col_k1, col_k2 = st.columns(2)
    with col_k1:
        gemini_key = st.text_input(
            "Gemini API key (opcional)",
            type="password",
            value=st.session_state.get("gemini_key", ""),
            help="Grátis no Google AI Studio. Lê imagem e PDF.",
            key="inp_gemini",
        )
        if gemini_key:
            st.session_state["gemini_key"] = gemini_key
    with col_k2:
        groq_key = st.text_input(
            "Groq API key (opcional)",
            type="password",
            value=st.session_state.get("groq_key", ""),
            help="Fallback só texto. Usado se Gemini estiver vazio.",
            key="inp_groq",
        )
        if groq_key:
            st.session_state["groq_key"] = groq_key

    uploads = st.file_uploader(
        "Arquivos (extrato, fatura, payslip, print, CSV…)",
        type=["pdf", "png", "jpg", "jpeg", "webp", "csv", "tsv", "txt", "md", "json", "zip"],
        accept_multiple_files=True,
    )
    mensagem = st.text_area(
        "Mensagem para o agent",
        placeholder=(
            "Ex.: Extrato Nubank de julho — marca a fatura como paga e "
            "atualiza o saldo do cartão. O pix de R$ 150 foi para o Alan."
        ),
        height=120,
    )

    c_send, c_hint = st.columns([1, 2])
    with c_send:
        enviar = st.button("Enviar ao agent", type="primary", use_container_width=True)
    with c_hint:
        st.caption(f"Pasta local: `{INBOX}`")

    if enviar:
        if not uploads and not (mensagem or "").strip():
            st.warning("Manda pelo menos um arquivo ou uma mensagem.")
        else:
            with st.spinner("Salvando e chamando o agent…"):
                meta = save_upload(uploads or [], mensagem)
                meta = processar_job(
                    meta,
                    gemini_key=st.session_state.get("gemini_key", ""),
                    groq_key=st.session_state.get("groq_key", ""),
                )
            st.session_state["ultimo_job"] = meta
            if meta.get("status") == "ok":
                st.success(f"Agent respondeu via **{meta.get('provedor')}** · id `{meta['id']}`")
            elif meta.get("status") == "fila":
                st.info(f"Salvo na fila · id `{meta['id']}` (sem API key — só arquivo guardado)")
            else:
                st.error(f"Falhou · id `{meta['id']}` · provedor `{meta.get('provedor')}`")

    ultimo = st.session_state.get("ultimo_job")
    if ultimo and ultimo.get("resposta"):
        st.divider()
        st.markdown("### Resposta do agent")
        st.markdown(ultimo["resposta"])

    st.divider()
    st.markdown("### Últimos envios")
    jobs = list_jobs(15)
    if not jobs:
        st.caption("Nenhum envio ainda.")
    else:
        for j in jobs[:10]:
            arqs = ", ".join(j.get("arquivos") or []) or "—"
            st.markdown(
                f"**`{j.get('id')}`** · {j.get('status', '?')} · "
                f"{j.get('provedor') or '—'} · {arqs}"
            )
            if j.get("mensagem"):
                st.caption(j["mensagem"][:160])
            prev = j.get("resposta_preview")
            if prev:
                with st.expander(f"Preview {j.get('id')}"):
                    st.write(prev)
