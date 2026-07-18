@echo off
cd /d "%~dp0"
echo Instalando dependencias (primeira vez pode demorar)...
python -m pip install -r requirements.txt -q
echo Importando TSV para SQLite...
python importar.py
if errorlevel 1 (
  echo ERRO no importar.py - veja a mensagem acima
  pause
  exit /b 1
)
echo Abrindo dashboard em http://localhost:8501
start http://localhost:8501
python -m streamlit run app.py
pause
