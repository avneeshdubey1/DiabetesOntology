# Launch both the FastAPI DIKW Backend (port 8000) and React Vite Frontend (port 5173)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting DIKW Diabetes Digital Twin Platform..." -ForegroundColor Cyan
Write-Host "  Backend API : http://127.0.0.1:8000 (Swagger: /docs)" -ForegroundColor Green
Write-Host "  Frontend UI : http://localhost:5173" -ForegroundColor Green

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root'; .\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\frontend'; npm run dev"
