"""Parâmetros de renda — Bidvest Noonan (ROI).

Fonte: payslip 10/07/2026 (rate 15.41).
Imposto projetado: ~12% (após sair do Emergency Tax do payslip).
"""
from __future__ import annotations

# --- Contrato / escala ---
RATE_HORA = 15.41  # €/h (payslip)
DIAS_SEMANA_A = 3  # 3 × 12h
DIAS_SEMANA_B = 4  # 4 × 12h
HORAS_DIA = 12
HORAS_QUINZENA = (DIAS_SEMANA_A + DIAS_SEMANA_B) * HORAS_DIA  # 84h

# --- Imposto ---
# Payslip atual: Emergency Tax (~50% neste recibo). Usuário projeta média ~12% após regularizar.
IMPOSTO_PCT = 0.12

# --- Frequência ---
# Payslip: "Insurable Wks" = 2 → pagamento a cada 2 semanas (quinzenal)
PAYSLIPS_POR_ANO = 26

# --- Câmbio (editável no dashboard) ---
EUR_BRL_PADRAO = 6.20  # aproximação — ajustar no painel


def bruto_quinzena(horas: float = HORAS_QUINZENA, rate: float = RATE_HORA) -> float:
    return round(horas * rate, 2)


def liquido_quinzena(
    horas: float = HORAS_QUINZENA,
    rate: float = RATE_HORA,
    imposto: float = IMPOSTO_PCT,
) -> float:
    return round(bruto_quinzena(horas, rate) * (1 - imposto), 2)


def bruto_mes(rate: float = RATE_HORA, imposto: float = IMPOSTO_PCT) -> float:
    return round(bruto_quinzena(rate=rate) * PAYSLIPS_POR_ANO / 12, 2)


def liquido_mes(rate: float = RATE_HORA, imposto: float = IMPOSTO_PCT) -> float:
    return round(liquido_quinzena(rate=rate, imposto=imposto) * PAYSLIPS_POR_ANO / 12, 2)


def liquido_semana(rate: float = RATE_HORA, imposto: float = IMPOSTO_PCT) -> float:
    return round(liquido_quinzena(rate=rate, imposto=imposto) / 2, 2)


def resumo(rate: float = RATE_HORA, imposto: float = IMPOSTO_PCT) -> dict:
    bq = bruto_quinzena(rate=rate)
    lq = liquido_quinzena(rate=rate, imposto=imposto)
    return {
        "rate": rate,
        "horas_quinzena": HORAS_QUINZENA,
        "horas_semana_a": DIAS_SEMANA_A * HORAS_DIA,
        "horas_semana_b": DIAS_SEMANA_B * HORAS_DIA,
        "imposto_pct": imposto,
        "bruto_quinzena": bq,
        "liquido_quinzena": lq,
        "liquido_semana": round(lq / 2, 2),
        "bruto_mes": round(bq * PAYSLIPS_POR_ANO / 12, 2),
        "liquido_mes": round(lq * PAYSLIPS_POR_ANO / 12, 2),
        "liquido_ano": round(lq * PAYSLIPS_POR_ANO, 2),
    }
