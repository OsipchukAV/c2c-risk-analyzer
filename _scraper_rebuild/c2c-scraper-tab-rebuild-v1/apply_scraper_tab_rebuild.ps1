param(
    [string]$ProjectRoot = (Get-Location).Path
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
$PatchRoot = Join-Path $PSScriptRoot 'files'
$RelativeFiles = @(
    'apps/scraper/services/common.py',
    'apps/scraper/services/kufar.py',
    'apps/scraper/services/av_by.py',
    'apps/scraper/services/onliner.py',
    'apps/scraper/utils.py',
    'apps/scraper/tasks.py',
    'apps/scraper/views.py',
    'apps/scraper/test_scraper_rebuild.py',
    'templates/dashboard.html'
)

foreach ($relative in $RelativeFiles) {
    $source = Join-Path $PatchRoot $relative
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Patch source is missing: $relative"
    }
}

$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$BackupRoot = Join-Path $ProjectRoot ("_scraper_tab_rebuild_backup_" + $stamp)
New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null
$Replaced = New-Object System.Collections.Generic.List[string]
$Created = New-Object System.Collections.Generic.List[string]
$Changed = New-Object System.Collections.Generic.List[string]

try {
    foreach ($relative in $RelativeFiles) {
        $source = Join-Path $PatchRoot $relative
        $target = Join-Path $ProjectRoot $relative
        $targetDir = Split-Path -Parent $target

        if (-not (Test-Path -LiteralPath $targetDir -PathType Container)) {
            New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
        }

        if (Test-Path -LiteralPath $target -PathType Leaf) {
            $backupFile = Join-Path $BackupRoot $relative
            $backupDir = Split-Path -Parent $backupFile
            New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
            Copy-Item -LiteralPath $target -Destination $backupFile -Force
            $Replaced.Add($relative)
        }
        else {
            $Created.Add($relative)
        }

        Copy-Item -LiteralPath $source -Destination $target -Force
        $Changed.Add($relative)
        Write-Host ("Updated: " + $relative)
    }

    $manifest = @{
        created_at = (Get-Date).ToString('o')
        project_root = $ProjectRoot
        replaced_files = @($Replaced.ToArray())
        created_files = @($Created.ToArray())
    }
    $manifestPath = Join-Path $BackupRoot 'manifest.json'
    $manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8

    Write-Host ''
    Write-Host 'Scraper tab rebuild installed successfully.'
    Write-Host 'All three scrapers use the same progress and page-diagnostic contract.'
    Write-Host ("Backup folder: " + $BackupRoot)
    Write-Host 'No database migrations or data deletion were performed.'
    Write-Host ('Rollback command: .\rollback_scraper_tab_rebuild.ps1 -ProjectRoot $PWD -BackupPath "' + $BackupRoot + '"')
}
catch {
    Write-Host 'Installation failed. Restoring files changed by this installer...' -ForegroundColor Red
    foreach ($relative in $Changed) {
        $target = Join-Path $ProjectRoot $relative
        if ($Replaced.Contains($relative)) {
            $backupFile = Join-Path $BackupRoot $relative
            if (Test-Path -LiteralPath $backupFile -PathType Leaf) {
                Copy-Item -LiteralPath $backupFile -Destination $target -Force
            }
        }
        elseif ($Created.Contains($relative)) {
            if (Test-Path -LiteralPath $target -PathType Leaf) {
                Remove-Item -LiteralPath $target -Force
            }
        }
    }
    throw
}
