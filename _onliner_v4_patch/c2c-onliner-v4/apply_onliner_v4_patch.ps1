param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = "Stop"
$PatchRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FilesRoot = Join-Path $PatchRoot "files"
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupRoot = Join-Path $ProjectRoot ("_onliner_v4_backup_" + $Stamp)
$RelativeFiles = @(
    "apps\scraper\services\onliner.py",
    "apps\scraper\tasks.py",
    "apps\scraper\test_onliner_v4.py",
    "templates\dashboard.html"
)

if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) { throw "Project folder not found: $ProjectRoot" }
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot "manage.py") -PathType Leaf)) { throw "manage.py not found. Run from the project root." }
foreach ($RelativeFile in $RelativeFiles) {
    $Source = Join-Path $FilesRoot $RelativeFile
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) { throw "Patch file missing: $Source" }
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
Write-Host "Onliner scraper v4 applied successfully." -ForegroundColor Green
Write-Host ("Backup folder: " + $BackupRoot)
Write-Host "Kufar and av.by were not changed. No database migrations or data deletion."
Write-Host "Onliner follows real pagination links, detects repeated page content, and separates DB duplicates from repeats in this run."
