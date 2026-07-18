# Dashboard Financeiro — Streamlit + SQLite

Roda **100% local** no seu PC. Dados vêm de `../dados/09-PLANILHA-PARCELAS-EXCEL.tsv`.

## Como abrir (mais fácil)

1. Vá na pasta `organizado\dashboard`
2. Dê **duplo clique** em `abrir-dashboard.bat`
3. O navegador abre em **http://localhost:8501**

Na primeira vez o Windows pode pedir permissão de rede (só localhost).

## Como abrir pelo terminal

```powershell
cd "C:\Users\Lenovo\Downloads\Arquivos finanças\organizado\dashboard"
python -m pip install -r requirements.txt
python importar.py
python -m streamlit run app.py
```

## Fluxo de atualização

1. Corrija as parcelas no Excel
2. Cole de volta em `organizado/dados/09-PLANILHA-PARCELAS-EXCEL.tsv`
3. No dashboard, clique **Atualizar dados do TSV** na barra lateral

## O que o painel mostra

- Semáforo: urgente / próximos 45 dias / em dia
- Saldos BRL e EUR separados (não misturados)
- Gráfico de compromisso mensal
- Barras de progresso até quitar
- Tabela filtrável de todas as parcelas
- Alertas do mês

## Arquivos

| Arquivo | Função |
|---------|--------|
| `app.py` | Dashboard Streamlit |
| `importar.py` | TSV → `financas.db` |
| `financas.db` | Banco SQLite (gerado) |
| `abrir-dashboard.bat` | Atalho Windows |
| `requirements.txt` | Dependências Python |
