@echo off
REM Chay MOT LAN tren may moi: tao venv, cai thu vien va Chromium.
cd /d "%~dp0"
where py >nul 2>nul && (py -3 -m venv venv) || (python -m venv venv)
if not exist "venv\Scripts\python.exe" goto loi
"venv\Scripts\python.exe" -m pip install -r requirements.txt || goto loi
"venv\Scripts\python.exe" -m playwright install chromium || goto loi
echo.
echo Cai dat xong. Bam dup giao-dien.bat de mo.
pause
exit /b 0
:loi
echo.
echo CAI DAT LOI. Kiem tra da cai Python 3.11 tro len chua (python.org, nho tich "Add to PATH").
pause
exit /b 1
