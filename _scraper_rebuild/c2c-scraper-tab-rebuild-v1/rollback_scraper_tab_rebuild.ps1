param(
    [string]$ProjectRoot = (Get-Location).Path,
    [Parameter(Mandatory = $true)]
    [string]$BackupPath
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
if (-not [System.IO.Path]::IsPathRooted($BackupPath)) {
    $BackupPath = Join-Path $ProjectRoot $BackupPath
}
$BackupPath = (Resolve-Path -LiteralPath $BackupPath).Path
$manifestPath = Join-Path $BackupPath 'manifest.json'
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
    throw 'Backup manifest.json was not found. No files were changed.'
}
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json

foreach ($relative in @($manifest.replaced_files)) {
    $backupFile = Join-Path $BackupPath $relative
    $target = Join-Path $ProjectRoot $relative
    if (-not (Test-Path -LiteralPath $backupFile -PathType Leaf)) {
        throw ("Backup file is missing: " + $relative + ". Rollback stopped before further changes.")
    }
}

foreach ($relative in @($manifest.replaced_files)) {
    $backupFile = Join-Path $BackupPath $relative
    $target = Join-Path $ProjectRoot $relative
    $targetDir = Split-Path -Parent $target
    if (-not (Test-Path -LiteralPath $targetDir -PathType Container)) {
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $backupFile -Destination $target -Force
    Write-Host ("Restored: " + $relative)
}

foreach ($relative in @($manifest.created_files)) {
    $target = Join-Path $ProjectRoot $relative
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        Remove-Item -LiteralPath $target -Force
        Write-Host ("Removed new file: " + $relative)
    }
}

Write-Host ''
Write-Host 'Scraper tab rebuild rolled back.'
Write-Host 'The backup folder was kept unchanged.'
