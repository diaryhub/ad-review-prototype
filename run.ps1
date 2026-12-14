# Starts the review API (8000) and the Streamlit UI (8501), each in its own window.
# First time:        python -m venv .venv ; .\.venv\Scripts\pip install -r requirements.txt
# Demo without keys: $env:LLM_PROVIDER = "offline" ; .\run.ps1

$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Error "No .venv found. Run the 'First time' commands above."; exit 1 }

$env:PYTHONIOENCODING = "utf-8"
$env:ANONYMIZED_TELEMETRY = "False"
Start-Process $py -ArgumentList "-m", "uvicorn", "review.api:app", "--port", "8000" -WorkingDirectory $root -WindowStyle Minimized
Start-Sleep -Seconds 3
Start-Process $py -ArgumentList "-m", "streamlit", "run", "frontend/app.py", "--server.port", "8501", "--server.headless", "true" -WorkingDirectory $root -WindowStyle Minimized

Write-Host "Review API : http://127.0.0.1:8000/docs"
Write-Host "Review UI  : http://localhost:8501"
