@echo off
title StutterPulse - Scarica tutto
setlocal EnableExtensions
cd /d "%~dp0"

echo StutterPulse - download componenti ufficiali
echo.
echo Questo file scarica e prepara:
echo   - Python 3.12 x64 con Tkinter, pip e venv, se manca
echo   - ambiente isolato .venv e psutil
echo   - Intel PresentMon CLI 2.x x64 ufficiale e verificato
echo   - Microsoft Visual C++ Redistributable x64
echo.
echo Uso:
echo   0_DOWNLOAD_EVERYTHING.bat            componenti necessari
echo   0_DOWNLOAD_EVERYTHING.bat full   anche CMake, Build Tools C++
echo                                  e compilazione helper nativi
echo.

set "SP_FULL="
if /I "%~1"=="completo" set "SP_FULL=-Full"
if /I "%~1"=="full" set "SP_FULL=-Full"
if /I "%~1"=="-Full" set "SP_FULL=-Full"

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%CD%\packaging\download_requirements.ps1" -Root "%CD%" %SP_FULL%
set "SP_CODE=%errorlevel%"

echo.
if "%SP_CODE%"=="0" (
    echo [OK] Tutto pronto. Ora fai doppio clic su StutterPulse.bat
) else (
    echo [ERRORE] Download non completato. Leggi il messaggio qui sopra.
)
echo.
pause
exit /b %SP_CODE%
