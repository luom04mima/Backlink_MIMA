@echo off
REM Bam dup de mo giao dien cau hinh va chay tool.
cd /d "%~dp0"
set "PY=venv\Scripts\python.exe"
if not exist "%PY%" set "PY=C:\Program Files\Python311\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" src\ui.py
if errorlevel 1 pause
