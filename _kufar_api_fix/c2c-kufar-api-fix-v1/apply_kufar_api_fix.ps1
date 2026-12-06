param(
    [string]$ProjectRoot = (Get-Location).Path
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path
if (-not (Test-Path -LiteralPath (Join-Path $root 'manage.py') -PathType Leaf)) {
    throw 'manage.py was not found. Run from the project root.'
}
$patchRoot = Join-Path $PSScriptRoot 'files'
$relativeFiles = @(
    'apps/scraper/services/kufar.py',
    'apps/scraper/tasks.py',
    'apps/scraper/views.py',
    'apps/scraper/test_scraper_rebuild.py',
    'templates/dashboard.html'
)
foreach ($relative in $relativeFiles) {
    if (-not (Test-Path -LiteralPath (Join-Path $patchRoot $relative) -PathType Leaf)) {
        throw "Patch source is missing: $relative"
    }
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backupRoot = Join-Path $root ("_kufar_api_fix_backup_" + $stamp)
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
$replaced = New-Object System.Collections.Generic.List[string]
$created = New-Object System.Collections.Generic.List[string]
$changed = New-Object System.Collections.Generic.List[string]
try {
    foreach ($relative in $relativeFiles) {
        $source = Join-Path $patchRoot $relative
        $target = Join-Path $root $relative
        $targetDir = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $targetDir -PathType Container)) {
            New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
        }
        if (Test-Path -LiteralPath $target -PathType Leaf) {
            $backup = Join-Path $backupRoot $relative
            New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
            Copy-Item -LiteralPath $target -Destination $backup -Force
            $replaced.Add($relative)
        } else {
            $created.Add($relative)
        }
        Copy-Item -LiteralPath $source -Destination $target -Force
        $changed.Add($relative)
        Write-Host ("Updated: " + $relative)
    }
    $manifest = @{
        created_at = (Get-Date).ToString('o')
        project_root = $root
        replaced_files = @($replaced.ToArray())
        created_files = @($created.ToArray())
    }
    $manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $backupRoot 'manifest.json') -Encoding UTF8
    Write-Host ''
    Write-Host 'Kufar API category fix installed.' -ForegroundColor Green
    Write-Host 'Kufar now uses cat=<leaf_id>; category 0 means all categories.'
    Write-Host 'Kufar category dropdown no longer exposes unverified parent/group IDs.'
    Write-Host 'av.by and Onliner scraper files were not changed.'
    Write-Host ("Backup folder: " + $backupRoot)
    Write-Host ('Rollback: powershell -ExecutionPolicy Bypass -File .\_kufar_api_fix\c2c-kufar-api-fix-v1\rollback_kufar_api_fix.ps1 -ProjectRoot $PWD -BackupPath "' + $backupRoot + '"')
} catch {
    Write-Host 'Install failed; restoring files changed by this installer...' -ForegroundColor Red
    foreach ($relative in $changed) {
        $target = Join-Path $root $relative
        if ($replaced.Contains($relative)) {
            $backup = Join-Path $backupRoot $relative
            if (Test-Path -LiteralPath $backup -PathType Leaf) { Copy-Item -LiteralPath $backup -Destination $target -Force }
        } elseif ($created.Contains($relative)) {
            if (Test-Path -LiteralPath $target -PathType Leaf) { Remove-Item -LiteralPath $target -Force }
        }
    }
    throw
}
