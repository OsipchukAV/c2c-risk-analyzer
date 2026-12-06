param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = "Stop"
$PatchRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FilesRoot = Join-Path $PatchRoot "files"
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupRoot = Join-Path $ProjectRoot ("_scraper_v2_backup_" + $Stamp)
$RelativeFiles = @(
    "apps\scraper\services\kufar.py",
    "apps\scraper\services\onliner.py",
    "apps\scraper\tasks.py",
    "templates\dashboard.html"
)

if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) {
    throw "Project folder not found: $ProjectRoot"
}
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot "manage.py") -PathType Leaf)) {
    throw "manage.py not found. Run this script from the C2C project folder."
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
    $DestinationFolder = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Force -Path $DestinationFolder | Out-Null

    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        $BackupFolder = Split-Path -Parent $Backup
        New-Item -ItemType Directory -Force -Path $BackupFolder | Out-Null
        Copy-Item -LiteralPath $Destination -Destination $Backup -Force
    }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
    Write-Host ("Updated: " + $RelativeFile)
}

Write-Host ""
Write-Host "C2C scraper v2 patch applied successfully." -ForegroundColor Green
Write-Host ("Backup folder: " + $BackupRoot)
Write-Host "No database migrations. Existing listings and risk assessments are preserved."
Write-Host "Kufar helper imports fixed; Onliner saves valid offers even without a price."
Write-Host "The scraper task now reports partial results and per-platform counters."
