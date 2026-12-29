@echo off
title StutterPulse - Build Windows
setlocal EnableExtensions
cd /d "%~dp0"
call "%~dp0_bootstrap.bat" ensure
if errorlevel 1 goto :FAILED
"%SP_PYTHON%" -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo [ERRORE] PyInstaller non e' installato nell'ambiente di build.
    echo Installa prima requirements-build.txt. Questo file non scarica nulla da solo.
    goto :FAILED
)
where cmake >nul 2>nul
if errorlevel 1 (
    echo [ERRORE] CMake non trovato: serve per helper ETW, overlay e backend shader.
    goto :FAILED
)
echo Build app desktop e componenti nativi...
powershell -NoProfile -ExecutionPolicy Bypass -File "%CD%\packaging\build_windows.ps1" -Python "%SP_PYTHON%" -Clean -RequireNativeHelper
if errorlevel 1 goto :FAILED
echo.
echo [OK] Build creata in dist\StutterPulse
echo [NOTA] Senza certificato Authenticode la build NON e' firmata.
echo [NOTA] PresentMon viene incluso solo con file ufficiale locale e hash verificato.
start "" explorer "%CD%\dist\StutterPulse"
pause
exit /b 0
:FAILED
echo.
echo [ERRORE] Build non completata.
pause
exit /b 1
