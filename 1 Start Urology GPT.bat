@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
echo Starting Urology GPT. Your browser will open when it is ready.
echo Keep this window open while you use it. Close it to stop.
.venv\Scripts\python.exe run.py --open
pause
