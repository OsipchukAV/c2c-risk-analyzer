param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $ProjectRoot).Path
$source = Join-Path $PSScriptRoot 'files\templates\dashboard.html'
$target = Join-Path $root 'templates\dashboard.html'

if (-not (Test-Path $source)) { throw "Patch template not found: $source" }
if (-not (Test-Path $target)) { throw "Project dashboard template not found: $target" }

$current = [System.IO.File]::ReadAllText($target, [System.Text.Encoding]::UTF8)
if (-not $current.Contains('id="onlinerCategorySearch"')) {
    throw 'Onliner category dropdown is missing. Install the existing Onliner v4/category UI patch first.'
}
if (-not $current.Contains('id="kufarCategory"') -or -not $current.Contains('id="avbyCategory"')) {
    throw 'Kufar/av.by fields were not found. No files changed.'
}
if ($current.Contains('id="kufarCategorySearch"') -and $current.Contains('id="avbyCategorySearch"')) {
    Write-Host 'Universal category selectors already installed. No files changed.' -ForegroundColor Yellow
    exit 0
}

$backupDir = Join-Path $root ("_all_marketplace_categories_backup_{0}" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
Copy-Item -LiteralPath $target -Destination (Join-Path $backupDir 'dashboard.html') -Force

$patched = [System.IO.File]::ReadAllText($source, [System.Text.Encoding]::UTF8)
[System.IO.File]::WriteAllText($target, $patched, [System.Text.UTF8Encoding]::new($false))

Write-Host 'Kufar, av.by and Onliner category dropdowns installed.' -ForegroundColor Green
Write-Host 'Updated: templates\dashboard.html'
Write-Host "Backup folder: $backupDir"
Write-Host 'No backend, parser, API, database or Celery files were changed.'
