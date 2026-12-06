param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $ProjectRoot).Path
if (-not (Test-Path -LiteralPath (Join-Path $root 'manage.py') -PathType Leaf)) {
    throw "manage.py not found. Run this script from the C2C project root."
}

$patchRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$sourceTemplate = Join-Path $patchRoot 'files\templates\dashboard.html'
$sourceMaintenance = Join-Path $patchRoot 'files\apps\listings\maintenance_views.py'
$targetTemplate = Join-Path $root 'templates\dashboard.html'
$targetUrls = Join-Path $root 'config\urls.py'
$targetMaintenance = Join-Path $root 'apps\listings\maintenance_views.py'

foreach ($path in @($sourceTemplate, $sourceMaintenance, $targetTemplate, $targetUrls)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required file not found: $path" }
}

# Validate the installed dashboard generation without requiring the old Onliner category widget.
$currentHtml = [System.IO.File]::ReadAllText($targetTemplate, [System.Text.Encoding]::UTF8)
$requiredBaseMarkers = @('id="scrapeCount"', 'id="startScrape"', 'id="kufarCategory"', 'id="avbyCategory"', 'id="onlinerForum"')
foreach ($marker in $requiredBaseMarkers) {
    if (-not $currentHtml.Contains($marker)) {
        throw "Current dashboard is not a compatible scraper dashboard (missing $marker). No files changed."
    }
}

$newHtml = [System.IO.File]::ReadAllText($sourceTemplate, [System.Text.Encoding]::UTF8)
foreach ($marker in @('id="kufarCategorySearch"', 'id="avbyCategorySearch"', 'id="onlinerCategorySearch"', 'id="tab-scrape"', 'id="tab-database"')) {
    if (-not $newHtml.Contains($marker)) { throw "Patch template is incomplete (missing $marker). No files changed." }
}

# Merge DB endpoints into the existing URL configuration; do not overwrite the user's routes.
$urls = [System.IO.File]::ReadAllText($targetUrls, [System.Text.Encoding]::UTF8)
$urlsOriginal = $urls
if ($urls -notmatch 'maintenance_views\s+import\s+.*database_status') {
    $routerMarker = 'router = DefaultRouter()'
    if (-not $urls.Contains($routerMarker)) { throw 'Could not find router initialization in config\urls.py. No files changed.' }
    $importLine = 'from apps.listings.maintenance_views import database_status, clear_database'
    $urls = $urls.Replace($routerMarker, ($importLine + "`r`n`r`n" + $routerMarker))
}
if ($urls -notmatch 'path\(["'']api/database/') {
    $routeBlock = @'
    path("api/database/", database_status, name="database-status"),
    path("api/database/clear/", clear_database, name="database-clear"),
'@
    $apiRouterLine = '(?m)^(\s*)path\(["'']api/["''],\s*include\(router\.urls\)\),\s*$'
    if ([regex]::IsMatch($urls, $apiRouterLine)) {
        $urls = [regex]::Replace($urls, $apiRouterLine, ('$1' + $routeBlock.TrimEnd() + "`r`n" + '$0'), 1)
    } else {
        throw 'Could not find path("api/", include(router.urls)) in config\urls.py. No files changed.'
    }
}

# Back up all changed targets before writing anything.
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backupRoot = Join-Path $root ("_all_marketplace_category_ui_backup_" + $stamp)
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
foreach ($target in @($targetTemplate, $targetUrls, $targetMaintenance)) {
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        $relative = $target.Substring($root.Length).TrimStart('\')
        $backup = Join-Path $backupRoot $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
        Copy-Item -LiteralPath $target -Destination $backup -Force
    }
}

[System.IO.File]::WriteAllText($targetTemplate, $newHtml, [System.Text.UTF8Encoding]::new($false))
[System.IO.File]::WriteAllText($targetUrls, $urls, [System.Text.UTF8Encoding]::new($false))
Copy-Item -LiteralPath $sourceMaintenance -Destination $targetMaintenance -Force

Write-Host ''
Write-Host 'Universal marketplace category UI installed.' -ForegroundColor Green
Write-Host 'Kufar, av.by and Onliner now have searchable named selectors with IDs/codes.'
Write-Host 'Onliner v4 diagnostics are retained in the dashboard template.'
Write-Host 'Database tab endpoints were merged without replacing existing URL routes.'
Write-Host ("Backup folder: " + $backupRoot)
Write-Host 'No database migrations, no scraping tasks, no listings, and no risk assessments were changed.'
