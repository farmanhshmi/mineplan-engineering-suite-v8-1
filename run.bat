@echo off
setlocal
cd /d "%~dp0"
title MinePlan Engineering Suite V8 Stage 1
echo MinePlan Engineering Suite V8 Stage 1 shuru ho raha hai...
echo.
set "PY="
call :check "py -3.12"
call :check "py -3.11"
call :check "py -3.10"
call :check "py -3.13"
call :check "py -3"
call :check "python"
if not defined PY goto nopython
echo Python mil gaya: %PY%
%PY% --version
echo.
%PY% -m pip --version >nul 2>&1
if errorlevel 1 (
  echo pip nahi mila, theek kar raha hun...
  %PY% -m ensurepip --upgrade
)
%PY% -c "import PyQt6, matplotlib, openpyxl, numpy" >nul 2>&1
if errorlevel 1 (
  echo Pehli dafa zaroori cheezein install ho rahi hain.
  echo Internet ON rakhein aur is kaali window ko band na karein.
  echo Is mein kuch minute lag sakte hain...
  echo.
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 goto installfail
  echo.
  echo Install ho gaya.
)
echo App khul raha hai, thoda intezar karein...
%PY% -u app.py 2>placer-error-log.txt
if errorlevel 1 goto appfail
echo.
echo App band ho gaya hai.
pause
exit /b 0

:check
if defined PY goto :eof
%~1 -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=%~1"
goto :eof

:nopython
echo ============================================================
echo Python nahi mila, ya bohat purana hai. Isi liye app nahi chali.
echo.
echo 1. Browser mein python.org kholein
echo 2. Python 3.12 download karke install karein
echo 3. Install ki pehli screen par "Add python.exe to PATH"
echo    wale box par tick zaroor karein
echo 4. Install ke baad is run.bat ko dobara double-click karein
echo ============================================================
echo Python nahi mila ya purana hai. > placer-error-log.txt
pause
exit /b 1

:installfail
echo.
echo ============================================================
echo Install nahi hua. Internet check karke run.bat dobara chalayein.
echo Agar phir bhi na ho to CHECK-ERROR.bat double-click karein,
echo phir placer-error-log.txt file mujhe bhej dein.
echo ============================================================
pause
exit /b 1

:appfail
echo.
echo ============================================================
echo App band ho gaya. Error neeche hai aur placer-error-log.txt
echo file mein bhi save ho gaya hai. Wo file mujhe bhej dein,
echo screenshot ki zaroorat nahi.
echo ============================================================
type placer-error-log.txt
echo.
pause
exit /b 1
