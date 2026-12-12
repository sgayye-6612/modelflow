# Starts everything ModelFlow needs, each server in its own window
$ROOT = $PSScriptRoot
docker compose -f "$ROOT\docker-compose.yml" up -d
Start-Process powershell -ArgumentList "-NoExit", "-Command", "conda activate modelflow; cd '$ROOT\fake-provider'; uvicorn server:app --port 9000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "conda activate modelflow; cd '$ROOT\backend'; uvicorn app.main:app --reload --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$ROOT\frontend'; npm run dev"
Write-Host "Starting... open http://localhost:3000 in about 20 seconds"
