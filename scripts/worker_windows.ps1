$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

if (-not (Test-Path '.env')) {
    throw 'Missing .env. Run setup_windows.ps1 first.'
}
if (-not (Test-Path '.venv\Scripts\celery.exe')) {
    throw 'Celery is not installed. Run setup_windows.ps1 first.'
}

& .\.venv\Scripts\celery.exe -A config worker --pool=solo --loglevel=INFO
