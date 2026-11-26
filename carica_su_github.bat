@echo off
chcp 65001 >nul
title Pubblica Monitor su GitHub Cloud (Gratis)
cd /d "%~dp0"

echo ====================================================================
echo   CARICAMENTO AUTOMATICO SU GITHUB PER MONITORAGGIO CLOUD OGNI ORA
echo ====================================================================
echo.
echo Prima di procedere:
echo 1. Vai su https://github.com/new
echo 2. Crea un repository VUOTO (es. chiamato "collector-revelation-monitor")
echo    (NON spuntare "Add a README file" o ".gitignore")
echo 3. Copia l'URL HTTPS del repository (es. https://github.com/TuoNome/collector-revelation-monitor.git)
echo.
set /p REPO_URL="Incolla qui l'URL del tuo repository GitHub e premi Invio: "

if "%REPO_URL%"=="" (
    echo [X] Nessun URL inserito. Operazione annullata.
    pause
    exit /b 1
)

git remote remove origin >nul 2>&1
git remote add origin "%REPO_URL%"
git branch -M main
echo.
echo Caricamento dei file su GitHub in corso (si aprira' il login GitHub se richiesto)...
git push -u origin main

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ====================================================================
    echo [OK] CODICE CARICATO CON SUCCESSO! (Il tuo config.json locale e' rimasto protetto!)
    echo.
    echo ULTIMO PASSO SU GITHUB (richiede 30 secondi):
    echo 1. Apri la pagina del tuo repository su GitHub -> scheda "Settings"
    echo 2. Nel menu a sinistra clicca "Secrets and variables" -> "Actions"
    echo 3. Clicca "New repository secret" e aggiungi questi 2 segreti:
    echo    - Name: TELEGRAM_BOT_TOKEN   (incolla il token dal tuo config.json)
    echo    - Name: TELEGRAM_CHAT_ID     (incolla 795579441)
    echo 4. Vai nella scheda "Actions", clicca sul workflow a sinistra -> "Run workflow",
    echo    spunta la casella di prova e premi il tasto verde "Run workflow"!
    echo ====================================================================
) else (
    echo.
    echo [X] Errore durante il caricamento. Verifica l'URL del repository e riprova.
)
pause
