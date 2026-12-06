$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host '=== C2C Risk Analyzer: Windows setup ===' -ForegroundColor Cyan

$PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if (-not $PythonLauncher) {
    throw 'Python Launcher (py.exe) was not found. Install Python 3.12, 3.13 or 3.14 and try again.'
}

$PythonVersion = (& py -3 -c "import sys; print(str(sys.version_info.major)+'.'+str(sys.version_info.minor))").Trim()
if ($LASTEXITCODE -ne 0) {
    throw 'Could not determine the Python version.'
}
if (@('3.12', '3.13', '3.14') -notcontains $PythonVersion) {
    throw "Unsupported Python version: $PythonVersion. Python 3.12, 3.13 or 3.14 is required."
}
Write-Host "Python version: $PythonVersion" -ForegroundColor Green

if (-not (Test-Path '.env')) {
    if (-not (Test-Path '.env.example')) {
        throw '.env.example was not found in the project root.'
    }

    $SecretKey = (& py -3 -c "import secrets; print(secrets.token_urlsafe(48))").Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($SecretKey)) {
        throw 'Could not generate the Django secret key.'
    }

    $DatabasePassword = (& py -3 -c "import secrets; print(secrets.token_hex(24))").Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($DatabasePassword)) {
        throw 'Could not generate the PostgreSQL password.'
    }

    $EnvText = Get-Content '.env.example' -Raw -Encoding UTF8
    $EnvText = $EnvText.Replace('replace-with-a-long-random-secret', $SecretKey)
    $EnvText = $EnvText.Replace('replace-with-a-strong-password', $DatabasePassword)
    $Utf8NoBom = New-Object System.Text.UTF8Encoding -ArgumentList $false
    [System.IO.File]::WriteAllText((Join-Path $ProjectRoot '.env'), $EnvText, $Utf8NoBom)
    Write-Host 'Created .env with generated secrets.' -ForegroundColor Green
}
else {
    Write-Host 'Existing .env found; it will be kept.' -ForegroundColor Yellow
}

if (-not (Test-Path '.venv\Scripts\python.exe')) {
    & py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not create the Python virtual environment.'
    }
}

$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw 'Could not upgrade pip.'
}

& $VenvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    throw 'Could not install Python dependencies.'
}

$DockerCommand = Get-Command docker -ErrorAction SilentlyContinue
if (-not $DockerCommand) {
    throw 'Docker was not found. Install and start Docker Desktop, then run this script again.'
}

& docker compose version
if ($LASTEXITCODE -ne 0) {
    throw 'Docker Compose is unavailable. Check that Docker Desktop is running and Compose is installed.'
}

& docker compose up -d db redis
if ($LASTEXITCODE -ne 0) {
    throw 'Could not start PostgreSQL and Redis with Docker Compose.'
}

& $VenvPython manage.py check
if ($LASTEXITCODE -ne 0) {
    throw 'Django system check failed.'
}

& $VenvPython manage.py migrate
if ($LASTEXITCODE -ne 0) {
    throw 'Django migrations failed.'
}

Write-Host ''
Write-Host 'Setup completed.' -ForegroundColor Green
Write-Host 'Next: ollama list'
Write-Host 'Create an admin user: .\.venv\Scripts\python.exe manage.py createsuperuser'
Write-Host 'Start the app: .\scripts\start_windows.ps1'
