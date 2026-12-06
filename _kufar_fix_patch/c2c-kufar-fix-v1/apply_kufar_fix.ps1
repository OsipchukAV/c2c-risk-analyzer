param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = 'Stop'
$PatchRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FilesRoot = Join-Path $PatchRoot 'files'
$Stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$BackupRoot = Join-Path $ProjectRoot ("_kufar_fix_backup_" + $Stamp)
$RelativeFiles = @(
    'apps\scraper\services\kufar.py',
    'apps\scraper\tasks.py',
    'templates\dashboard.html',
    'apps\scraper\test_kufar_v3.py'
)

if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) {
    throw "Project folder not found: $ProjectRoot"
}
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'manage.py') -PathType Leaf)) {
    throw 'manage.py not found. Run the installer against the C2C project root.'
}
foreach ($RelativeFile in $RelativeFiles) {
    $Source = Join-Path $FilesRoot $RelativeFile
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        throw "Patch file is missing: $Source"
    }
}

New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null
foreach ($RelativeFile in $RelativeFiles) {
    $Source = Join-Path $FilesRoot $RelativeFile
    $Destination = Join-Path $ProjectRoot $RelativeFile
    $Backup = Join-Path $BackupRoot $RelativeFile
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Destination) | Out-Null
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Backup) | Out-Null
        Copy-Item -LiteralPath $Destination -Destination $Backup -Force
    }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
    Write-Host ("Updated: " + $RelativeFile)
}

Write-Host ''
Write-Host 'Kufar scraper fix installed.' -ForegroundColor Green
Write-Host 'Kufar category filter now uses the API parameter `cat` (not `prn`).'
Write-Host 'Kufar now continues through duplicate-only pages until target, end cursor, repeated cursor, or 25-page safety limit.'
Write-Host 'Progress includes per-page diagnostics and separate database/repeated-in-run counters.'
Write-Host 'Onliner v4 and av.by parser logic are unchanged.'
Write-Host ("Backup folder: " + $BackupRoot)
Write-Host 'No database migrations, no listing deletion, and no risk-assessment changes.'
