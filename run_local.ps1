$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

Write-Host "Project root: $projectRoot"

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python was not found in PATH. Install Python 3.11+ and try again."
}

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}
else {
    Write-Host "Using existing virtual environment."
}

Write-Host "Installing dependencies..."
& $venvPython -m pip install -r requirements.txt

if (-not (Test-Path ".env")) {
    Write-Host "Creating .env from .env.example..."
    Copy-Item ".env.example" ".env"
}
else {
    Write-Host "Using existing .env file."
}

Write-Host "Starting application..."
& $venvPython main.py @args
