@echo off
cd /d "%~dp0"
title Maple Key Estates - Local Server

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found at .venv\Scripts\python.exe
    pause
    exit /b 1
)

powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
if %errorlevel%==0 (
    echo Local server is already running on http://127.0.0.1:8000
    start "" "http://127.0.0.1:8000/"
    start "" "http://127.0.0.1:8000/dashboard"
    timeout /t 3 >nul
    exit /b 0
)

echo Starting local server on http://127.0.0.1:8000 ...
start "" /b powershell -NoProfile -Command "for ($i=0; $i -lt 40; $i++) { Start-Sleep -Milliseconds 500; try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000/'; Start-Process 'http://127.0.0.1:8000/dashboard'; break } } catch {} }"

".venv\Scripts\python.exe" -m uvicorn api:app --host 127.0.0.1 --port 8000
