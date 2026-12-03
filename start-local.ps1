# Run Axiom on this computer as a product (not in development mode).
#   powershell -ExecutionPolicy Bypass -File start-local.ps1          # build and start
#   powershell -ExecutionPolicy Bypass -File start-local.ps1 -NoBuild # start the last build
# Opens http://localhost:3000. Stop with Ctrl+C in each window.
# Uses backend/.env. Without an AI model running, every check still works; only the AI
# extras (AI re-reading of messy invoices, written summaries, chat) are skipped.
param([switch]$NoBuild)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

foreach ($port in 3000, 8000) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Port $port is already in use. Stop 'npm run dev' / uvicorn first." -ForegroundColor Red
        exit 1
    }
}

Push-Location "$root\backend"
& .\.venv\Scripts\python.exe -m alembic upgrade head
if (-not $?) { Pop-Location; throw "Database migration failed" }
Pop-Location

Start-Process powershell -WorkingDirectory "$root\backend" -ArgumentList "-NoExit", "-Command",
    ".\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1"

Push-Location "$root\frontend"
if (-not $NoBuild) {
    npm run build
    if (-not $?) { Pop-Location; throw "Frontend build failed" }
}
Pop-Location
Start-Process powershell -WorkingDirectory "$root\frontend" -ArgumentList "-NoExit", "-Command", "npm run start"

Start-Sleep -Seconds 6
Start-Process "http://localhost:3000"
