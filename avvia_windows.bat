@echo off
rem Avvio della Biblioteca su Windows (doppio clic)
cd /d "%~dp0"
if not exist .venv (
    echo Prima installazione in corso, attendere...
    py -3 -m venv .venv || (echo Python non trovato: installalo da https://www.python.org/downloads/ & pause & exit /b 1)
)
.venv\Scripts\python -m pip install --quiet --disable-pip-version-check -r requirements.txt || (echo Installazione non riuscita: controlla la connessione a internet. & pause & exit /b 1)
.venv\Scripts\python avvia.py --rete
pause
