@echo off
title StutterPulse - Amministratore
setlocal EnableExtensions
cd /d "%~dp0"
net session >nul 2>&1
if not errorlevel 1 goto :ADMIN_OK
echo L'elevazione serve solo per cattura ETW/PresentMon reale.
echo Windows mostrera' ora la richiesta UAC.
set "SP_BAT=%~f0"
set "SP_DIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:SP_BAT -WorkingDirectory $env:SP_DIR -Verb RunAs"
exit /b %errorlevel%
:ADMIN_OK
call "%~dp0_bootstrap.bat" check
if errorlevel 1 (
    echo.
    echo Non installo dipendenze da Amministratore.
    echo Chiudi questa finestra ed esegui StutterPulse.bat normalmente.
    pause
    exit /b 1
)
"%SP_PYTHON%" "%CD%\packaging\quick_check.py" --root "%CD%" --strict-runtime
if errorlevel 1 goto :FAILED
echo [ATTENZIONE] L'intera app gira elevata: usa solo file StutterPulse fidati.
if exist "%SP_PYTHONW%" (
    start "" "%SP_PYTHONW%" "%CD%\desktop_app.py"
    exit /b 0
)
"%SP_PYTHON%" "%CD%\desktop_app.py"
exit /b %errorlevel%
:FAILED
pause
exit /b 1
