# Finanças JP — app (público)

Dashboard Streamlit. **Dados sensíveis NÃO ficam neste repo** — vão nos Secrets do Streamlit Cloud.

## Deploy
1. https://share.streamlit.io → New app
2. Repo: este (público)
3. Main file: `organizado/dashboard/app.py`
4. Secrets: cole `APP_PASSWORD`, `PARCELAS_TSV` e `GASTOS_CSV`

Gere o bloco de secrets na máquina local (repo privado completo):
```bash
cd organizado/dashboard
python gerar_secrets_deploy.py
```

Repo privado com docs/evidências: https://github.com/JoaoPauloMartins072/Finan-asJP
