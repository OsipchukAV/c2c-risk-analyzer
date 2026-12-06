param(
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$BackupPath
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path
if ([System.IO.Path]::IsPathRooted($BackupPath)) { $backupRoot = $BackupPath } else { $backupRoot = Join-Path $root $BackupPath }
$backupRoot = (Resolve-Path -LiteralPath $backupRoot).Path
$manifestPath = Join-Path $backupRoot 'manifest.json'
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw 'Backup manifest not found.' }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
foreach ($relative in $manifest.replaced_files) {
    $source = Join-Path $backupRoot $relative
    $target = Join-Path $root $relative
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "Backup file missing: $relative" }
    Copy-Item -LiteralPath $source -Destination $target -Force
    Write-Host ("Restored: " + $relative)
}
foreach ($relative in $manifest.created_files) {
    $target = Join-Path $root $relative
    if (Test-Path -LiteralPath $target -PathType Leaf) { Remove-Item -LiteralPath $target -Force; Write-Host ("Removed created file: " + $relative) }
}
Write-Host 'Rollback completed. Backup folder was retained.' -ForegroundColor Green
