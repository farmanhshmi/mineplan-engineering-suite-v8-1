@echo off
setlocal
cd /d "%~dp0"
title Placer Planner - Error Check
echo Error check ho raha hai, thoda intezar karein...
set "LOG=placer-error-log.txt"
echo MinePlan Engineering Suite V8 Stage 1 - error check > "%LOG%"
echo Date: %DATE% %TIME% >> "%LOG%"
echo Folder: %CD% >> "%LOG%"
echo. >> "%LOG%"
echo --- Windows --- >> "%LOG%"
ver >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- Python kahan hai --- >> "%LOG%"
where py >> "%LOG%" 2>&1
where python >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- Python versions --- >> "%LOG%"
py -0p >> "%LOG%" 2>&1
py -3 --version >> "%LOG%" 2>&1
python --version >> "%LOG%" 2>&1
echo. >> "%LOG%"
set "PY="
call :check "py -3.12"
call :check "py -3.11"
call :check "py -3.10"
call :check "py -3.13"
call :check "py -3"
call :check "python"
if not defined PY goto nopython
echo Chuna gaya Python: %PY% >> "%LOG%"
%PY% -c "import sys; print(sys.executable); print(sys.version)" >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- pip --- >> "%LOG%"
%PY% -m pip --version >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- Zaroori cheezein import test --- >> "%LOG%"
%PY% -c "import PyQt6; print('PyQt6 OK')" >> "%LOG%" 2>&1
%PY% -c "import matplotlib; print('matplotlib OK', matplotlib.__version__)" >> "%LOG%" 2>&1
%PY% -c "import openpyxl; print('openpyxl OK', openpyxl.__version__)" >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- Planning engine test (GUI ke baghair) --- >> "%LOG%"
%PY% -c "import planning_core as pc; m=pc.metrics(pc.sample_project()); print('Engine OK, sample NPV USD:', round(m['npv'])); print('Gold oz:', round(m['oz'],1))" >> "%LOG%" 2>&1
echo. >> "%LOG%"
echo --- App import test --- >> "%LOG%"
%PY% -c "import ast; ast.parse(open('app.py', encoding='utf-8').read()); print('app.py syntax OK')" >> "%LOG%" 2>&1
goto done

:check
if defined PY goto :eof
%~1 -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=%~1"
goto :eof

:nopython
echo Python nahi mila ya 3.10 se purana hai. >> "%LOG%"
echo Hal: python.org se Python 3.12 install karein, "Add python.exe to PATH" par tick karein. >> "%LOG%"

:done
echo.
echo ============================================================
echo Check mukammal ho gaya.
echo Isi folder mein placer-error-log.txt file ban gayi hai.
echo Wo file mujhe bhej dein, main dekh kar theek kar dunga.
echo Screenshot ki zaroorat nahi.
echo ============================================================
echo.
type "%LOG%"
echo.
pause
exit /b 0
