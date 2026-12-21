@echo off
cd /d "%~dp0"
set PY=
py -3 --version >nul 2>&1 && set PY=py -3
if not defined PY python --version >nul 2>&1 && set PY=python
if not defined PY (
  echo Python nahi mila. python.org se install karein, "Add Python to PATH" tick karein.
  pause
  exit /b 1
)
%PY% -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
  echo Install nahi hua. Internet check karke dobara chalayein.
  pause
  exit /b 1
)
%PY% -m PyInstaller --onefile --windowed --name MinePlanV8 app.py
echo EXE ready hai: dist\MinePlanV8.exe
pause
