param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = "Stop"
$PatchRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FilesRoot = Join-Path $PatchRoot "files"
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupRoot = Join-Path $ProjectRoot ("_complete_patch_backup_" + $Stamp)
$RelativeFiles = @(
    "apps\listings\maintenance_views.py",
    "config\urls.py",
    "templates\dashboard.html",
    "apps\scraper\services\kufar.py",
    "apps\scraper\services\onliner.py",
    "apps\scraper\tasks.py"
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
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Destination) | Out-Null
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Backup) | Out-Null
        Copy-Item -LiteralPath $Destination -Destination $Backup -Force
    }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
    Write-Host ("Updated: " + $RelativeFile)
}

Write-Host ""
Write-Host "C2C combined scraper + database management patch applied." -ForegroundColor Green
Write-Host ("Backup folder: " + $BackupRoot)
Write-Host "Includes Kufar helper import fix, Onliner deeper scan, scrape counters, and database cleanup tab."
Write-Host "No database migrations. Existing listings and risk assessments are preserved."
