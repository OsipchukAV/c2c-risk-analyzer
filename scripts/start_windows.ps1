$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

if (-not (Test-Path '.env')) {
    throw 'Missing .env. Run .\scripts\setup_windows.ps1 first.'
}
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    throw 'Missing virtual environment. Run .\scripts\setup_windows.ps1 first.'
}

# The Compose Redis host port in this setup is 6380. Do not silently use
# another project's Redis instance on localhost:6379.
$envLines = Get-Content '.env'
$redisUrl = $envLines | Where-Object { $_ -match '^REDIS_URL=' } | Select-Object -First 1
$resultBackend = $envLines | Where-Object { $_ -match '^CELERY_RESULT_BACKEND=' } | Select-Object -First 1
if (-not $redisUrl -or $redisUrl -match '127\.0\.0\.1:6379') {
    throw 'Set REDIS_URL=redis://127.0.0.1:6380/0 in .env before starting.'
}
if (-not $resultBackend -or $resultBackend -match '127\.0\.0\.1:6379') {
    throw 'Set CELERY_RESULT_BACKEND=redis://127.0.0.1:6380/1 in .env before starting.'
}

Write-Host 'Starting PostgreSQL and Redis containers...' -ForegroundColor Cyan
docker compose up -d db redis
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose failed to start db/redis.' }

Write-Host 'Checking Redis...' -ForegroundColor Cyan
$redisPing = docker exec c2c_redis redis-cli ping
if ($LASTEXITCODE -ne 0 -or $redisPing -ne 'PONG') {
    throw 'Redis health check failed. Check docker compose ps and port 6380.'
}

Write-Host 'Applying database migrations...' -ForegroundColor Cyan
& .\.venv\Scripts\python.exe manage.py migrate
if ($LASTEXITCODE -ne 0) { throw 'Django migrations failed.' }

# Celery on Windows is best-effort; pool=solo is used for local development.
$workerScript = Join-Path $PSScriptRoot 'worker_windows.ps1'
$workerArgs = "-NoExit -ExecutionPolicy Bypass -File `"$workerScript`""
Start-Process -FilePath 'powershell.exe' -ArgumentList $workerArgs

Write-Host 'Starting Django at http://127.0.0.1:8000/' -ForegroundColor Green
& .\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
