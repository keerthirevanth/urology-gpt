@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist documents mkdir documents
echo Reading the documents folder...
.venv\Scripts\python.exe -m urogpt.ingest
echo.
echo If the app is open, close it and start it again to use the new documents.
pause
