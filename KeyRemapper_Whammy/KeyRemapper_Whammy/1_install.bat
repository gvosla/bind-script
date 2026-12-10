@echo off
cd /d "%~dp0"
echo ==============================================
echo   Key Remapper - Setup
echo ==============================================

set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
    python --version >nul 2>nul && set "PY=python"
)

if not defined PY (
    echo Python not found. Downloading and installing...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile '%TEMP%\python_setup.exe'"
    if not exist "%TEMP%\python_setup.exe" (
        echo Could not download Python. Check your internet connection.
        pause
        exit /b 1
    )
    "%TEMP%\python_setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_tcltk=1 Include_pip=1
    del "%TEMP%\python_setup.exe" >nul 2>nul
    set PY="%LocalAppData%\Programs\Python\Python312\python.exe"
)

echo Using: %PY%
%PY% --version
if errorlevel 1 (
    echo Python did not start. Run 1_install.bat again.
    pause
    exit /b 1
)

echo.
echo Installing libraries...
echo (A window for the ViGEmBus gamepad driver may appear - accept it,
echo  it is needed for the whammy key.)
%PY% -m pip install --upgrade pip
%PY% -m pip install -r 1_requirements.txt
if errorlevel 1 (
    echo Library installation failed.
    pause
    exit /b 1
)

echo.
echo ==============================================
echo   Done! Now run 2_start.bat
echo ==============================================
pause
