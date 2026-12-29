@echo off
REM Bootstrap condiviso StutterPulse. Uso: call _bootstrap.bat ensure|check
setlocal EnableExtensions
cd /d "%~dp0"
set "SP_MODE=%~1"
if "%SP_MODE%"=="" set "SP_MODE=check"

if /I not "%OS%"=="Windows_NT" goto :NOT_WINDOWS
set "SP_ARCH=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "SP_ARCH=%PROCESSOR_ARCHITEW6432%"
if /I not "%SP_ARCH%"=="AMD64" goto :BAD_ARCH

set "SP_VENV=%CD%\.venv"
call :SET_RUNTIME_PATHS
call :VALIDATE_VENV
if not errorlevel 1 goto :CHECK_REQUIREMENTS

REM Se la cartella app e' di sola lettura, usa un runtime per-utente.
call :CHECK_WRITABLE "%CD%"
if errorlevel 1 if defined LOCALAPPDATA (
    set "SP_VENV=%LOCALAPPDATA%\StutterPulse\runtime\venv"
    call :SET_RUNTIME_PATHS
    call :VALIDATE_VENV
    if not errorlevel 1 goto :CHECK_REQUIREMENTS
)

if /I "%SP_MODE%"=="check" goto :MISSING
if /I not "%SP_MODE%"=="ensure" goto :MISSING

echo [*] Preparo l'ambiente isolato StutterPulse...
call :FIND_PYTHON
if not defined PY_EXE goto :NO_PYTHON
echo [OK] Python compatibile trovato.
"%PY_EXE%" --version

if exist "%SP_VENV%" (
    echo [!] L'ambiente esistente non supera i controlli.
    set "SP_REPAIR="
    set /p SP_REPAIR=Lo sposto in una cartella di backup e lo ricreo? [S/N]: 
    if /I not "%SP_REPAIR%"=="S" goto :REPAIR_REFUSED
    for /f "usebackq delims=" %%T in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"`) do set "SP_STAMP=%%T"
    if not defined SP_STAMP set "SP_STAMP=backup"
    ren "%SP_VENV%" "venv_backup_%SP_STAMP%"
    if errorlevel 1 goto :REPAIR_FAILED
    echo [OK] Vecchio ambiente conservato come venv_backup_%SP_STAMP%
)

for %%D in ("%SP_VENV%") do if not exist "%%~dpD" mkdir "%%~dpD"
"%PY_EXE%" -m venv "%SP_VENV%"
if errorlevel 1 goto :VENV_FAILED
if not exist "%SP_PYTHON%" goto :VENV_FAILED
call :INSTALL_REQUIREMENTS
if errorlevel 1 goto :PIP_FAILED
call :VALIDATE_VENV
if errorlevel 1 goto :VALIDATE_FAILED
goto :OK

:CHECK_REQUIREMENTS
call :REQUIREMENTS_CURRENT
if not errorlevel 1 goto :OK
if /I "%SP_MODE%"=="check" goto :MISSING
echo [*] Dipendenze da aggiornare nell'ambiente isolato...
call :INSTALL_REQUIREMENTS
if errorlevel 1 goto :PIP_FAILED
call :VALIDATE_VENV
if errorlevel 1 goto :VALIDATE_FAILED
goto :OK

:OK
endlocal & set "SP_PYTHON=%SP_PYTHON%" & set "SP_PYTHONW=%SP_PYTHONW%" & set "SP_VENV=%SP_VENV%"
exit /b 0

:NOT_WINDOWS
echo [ERRORE] Questo avvio e' per Windows 10/11 a 64 bit.
endlocal
exit /b 2

:BAD_ARCH
echo [ERRORE] Architettura non supportata: %SP_ARCH%
echo Serve Windows x64 per PresentMon e componenti nativi.
endlocal
exit /b 2

:MISSING
echo [ERRORE] Ambiente StutterPulse non pronto o non aggiornato.
echo Esegui StutterPulse.bat senza privilegi Amministratore.
endlocal
exit /b 1

:NO_PYTHON
echo [ERRORE] Python compatibile non trovato.
echo Serve Python 3.10-3.13 a 64 bit, con Tkinter, pip e venv.
echo Esegui 0_DOWNLOAD_EVERYTHING.bat: scarica Python ufficiale e le dipendenze.
echo La versione installer EXE non richiedera' Python.
endlocal
exit /b 2

:REPAIR_REFUSED
echo [ANNULLATO] Nessuna cartella e' stata modificata.
endlocal
exit /b 3

:REPAIR_FAILED
echo [ERRORE] Impossibile spostare il vecchio ambiente. Chiudi StutterPulse e riprova.
endlocal
exit /b 4

:VENV_FAILED
echo [ERRORE] Creazione ambiente isolato fallita.
endlocal
exit /b 5

:PIP_FAILED
echo [ERRORE] Installazione dipendenze fallita. Controlla connessione e antivirus.
endlocal
exit /b 6

:VALIDATE_FAILED
echo [ERRORE] L'ambiente creato non supera la verifica finale.
endlocal
exit /b 7

:SET_RUNTIME_PATHS
set "SP_PYTHON=%SP_VENV%\Scripts\python.exe"
set "SP_PYTHONW=%SP_VENV%\Scripts\pythonw.exe"
goto :eof

:CHECK_WRITABLE
set "SP_WRITE_TEST=%~1\.stutterpulse-write-test-%RANDOM%-%RANDOM%.tmp"
> "%SP_WRITE_TEST%" echo ok 2>nul
if errorlevel 1 exit /b 1
del /q "%SP_WRITE_TEST%" >nul 2>nul
exit /b 0

:VALIDATE_VENV
if not exist "%SP_PYTHON%" exit /b 1
"%SP_PYTHON%" -c "import sys,struct,tkinter,pip,psutil; ok=(3,10)<=sys.version_info[:2]<=(3,13) and struct.calcsize('P')==8; raise SystemExit(0 if ok else 1)" >nul 2>nul
exit /b %errorlevel%

:REQUIREMENTS_CURRENT
if not exist "%SP_VENV%\.stutterpulse-requirements.txt" exit /b 1
fc /b "%CD%\requirements.txt" "%SP_VENV%\.stutterpulse-requirements.txt" >nul 2>nul
exit /b %errorlevel%

:INSTALL_REQUIREMENTS
"%SP_PYTHON%" -m pip install --disable-pip-version-check --no-input -r "%CD%\requirements.txt"
if errorlevel 1 exit /b 1
copy /y "%CD%\requirements.txt" "%SP_VENV%\.stutterpulse-requirements.txt" >nul 2>nul
if errorlevel 1 echo [!] Dipendenze installate, ma non riesco a salvare il promemoria requisiti.
exit /b 0

:FIND_PYTHON
set "PY_EXE="
for %%V in (3.12 3.11 3.13 3.10) do if not defined PY_EXE call :TRY_PY_LAUNCHER %%V
if defined PY_EXE goto :eof
call :TRY_COMMAND python
if defined PY_EXE goto :eof
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not defined PY_EXE call :CHECK_PY_FILE "%%~fD\python.exe"
if defined PY_EXE goto :eof
for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-*") do if not defined PY_EXE call :CHECK_PY_FILE "%%~fD\python.exe"
if defined PY_EXE goto :eof
for /d %%D in ("%ProgramFiles%\Python3*") do if not defined PY_EXE call :CHECK_PY_FILE "%%~fD\python.exe"
if defined PY_EXE goto :eof
for /d %%D in ("%SystemDrive%\Python3*") do if not defined PY_EXE call :CHECK_PY_FILE "%%~fD\python.exe"
goto :eof

:TRY_PY_LAUNCHER
py -%~1 -c "import sys; print(sys.executable)" >nul 2>nul
if errorlevel 1 goto :eof
for /f "usebackq delims=" %%P in (`py -%~1 -c "import sys; print(sys.executable)" 2^>nul`) do if not defined PY_EXE call :CHECK_PY_FILE "%%~P"
goto :eof

:TRY_COMMAND
%~1 -c "import sys; print(sys.executable)" >nul 2>nul
if errorlevel 1 goto :eof
for /f "usebackq delims=" %%P in (`%~1 -c "import sys; print(sys.executable)" 2^>nul`) do if not defined PY_EXE call :CHECK_PY_FILE "%%~P"
goto :eof

:CHECK_PY_FILE
if not exist "%~1" goto :eof
"%~1" -c "import sys,struct,tkinter,pip,venv; ok=(3,10)<=sys.version_info[:2]<=(3,13) and struct.calcsize('P')==8; raise SystemExit(0 if ok else 1)" >nul 2>nul
if errorlevel 1 goto :eof
set "PY_EXE=%~1"
goto :eof
