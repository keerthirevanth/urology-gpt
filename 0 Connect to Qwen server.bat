@echo off
cd /d "%~dp0"
title Connection to the Qwen server
if not exist server\address.txt (
  echo Create server\address.txt with one line: username@server
  pause
  exit /b 1
)
set /p TARGET=<server\address.txt
echo Type your SERVER password and press Enter. Nothing shows while you type.
echo After that this window stays quiet. Keep it open while you use Urology GPT.
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:11500:127.0.0.1:11434 %TARGET%
echo The connection has closed.
pause
