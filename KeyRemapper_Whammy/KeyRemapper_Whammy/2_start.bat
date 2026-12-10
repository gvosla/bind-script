@echo off
cd /d "%~dp0"
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw 2_remapper.py
    exit /b
)
where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw 2_remapper.py
    exit /b
)
if exist "%LocalAppData%\Programs\Python\Python312\pythonw.exe" (
    start "" "%LocalAppData%\Programs\Python\Python312\pythonw.exe" 2_remapper.py
    exit /b
)
echo Python not found. Run 1_install.bat first.
pause
