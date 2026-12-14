@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
 echo Python launcher not found. Install Python 3.12 or 3.13 from python.org.
 pause
 exit /b 1
)
if not exist .venv\Scripts\python.exe (
 py -3.12 -m venv .venv
 if errorlevel 1 py -3 -m venv .venv
 if errorlevel 1 goto fail
)
if not exist .venv\newsx_installed (
 .venv\Scripts\python.exe -m pip install -r requirements.txt
 if errorlevel 1 goto fail
 echo installed>.venv\newsx_installed
)
.venv\Scripts\python.exe -m newsx.app
pause
exit /b
:fail
echo Setup failed. Check Python and your internet connection.
pause
exit /b 1
