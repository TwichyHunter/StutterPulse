@echo off
title StutterPulse
setlocal EnableExtensions
cd /d "%~dp0"
echo StutterPulse - preparazione e avvio
echo.
call "%~dp0_bootstrap.bat" ensure
set "SP_BOOT_CODE=%errorlevel%"
if "%SP_BOOT_CODE%"=="0" goto :BOOTSTRAP_OK
if "%SP_BOOT_CODE%"=="3" goto :FAILED
echo.
echo Componenti mancanti: avvio 0_DOWNLOAD_EVERYTHING automaticamente...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%CD%\packaging\download_requirements.ps1" -Root "%CD%"
if errorlevel 1 goto :FAILED
call "%~dp0_bootstrap.bat" ensure
if errorlevel 1 goto :FAILED
:BOOTSTRAP_OK
"%SP_PYTHON%" "%CD%\packaging\quick_check.py" --root "%CD%" --strict-runtime
if errorlevel 1 goto :FAILED
echo.
echo Avvio dell'app desktop...
if exist "%SP_PYTHONW%" (
    start "" "%SP_PYTHONW%" "%CD%\desktop_app.py"
    exit /b 0
)
"%SP_PYTHON%" "%CD%\desktop_app.py"
exit /b %errorlevel%
:FAILED
echo.
echo [ERRORE] StutterPulse non e' pronto. Leggi il messaggio qui sopra.
echo Per un report redatto usa Sistema ^> Esporta report nell'app.
pause
exit /b 1
