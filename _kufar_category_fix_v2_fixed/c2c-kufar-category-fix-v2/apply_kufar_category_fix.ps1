param(
    [Parameter(Mandatory=$true)]
    [string]$ProjectRoot
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path $ProjectRoot).Path
$PatchRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FilesRoot = Join-Path $PatchRoot 'files'
$Targets = @(
    'apps/scraper/services/kufar.py',
    'apps/scraper/tasks.py',
    'apps/scraper/views.py',
    'apps/scraper/test_kufar_v3.py',
    'templates/dashboard.html'
)
foreach ($rel in $Targets) {
    $dest = Join-Path $ProjectRoot ($rel -replace '/', '\')
    if (-not (Test-Path $dest)) { throw "Required project file not found: $rel" }
}
$dashPath = Join-Path $ProjectRoot 'templates\dashboard.html'
$dash = [System.IO.File]::ReadAllText($dashPath)
if ($dash -notmatch 'id="kufarCategory"' -or $dash -notmatch 'option value="5000"') {
    throw 'Kufar category selector not found. No files were changed.'
}
if ($dash -notmatch 'option value="0"') {
    throw 'All-categories option not found. No files were changed.'
}
$viewsPath = Join-Path $ProjectRoot 'apps\scraper\views.py'
$viewsCheck = [System.IO.File]::ReadAllText($viewsPath)
if ($viewsCheck -notmatch 'kufar_category') { throw 'Scraper API serializer not found. No files were changed.' }
$tasksPath = Join-Path $ProjectRoot 'apps\scraper\tasks.py'
$tasksCheck = [System.IO.File]::ReadAllText($tasksPath)
if ($tasksCheck -notmatch 'kufar_category\s*=\s*5000' -and $tasksCheck -notmatch 'kufar_category\s*=\s*0') {
    throw 'Unexpected scraper task signature. No files were changed.'
}

$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backup = Join-Path $ProjectRoot ("_kufar_category_fix_backup_" + $stamp)
New-Item -ItemType Directory -Path $backup | Out-Null
foreach ($rel in $Targets) {
    $src = Join-Path $ProjectRoot ($rel -replace '/', '\')
    $dst = Join-Path $backup ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
    Copy-Item $src $dst -Force
}

# Install only the Kufar implementation and its regression tests.
Copy-Item (Join-Path $FilesRoot 'apps\scraper\services\kufar.py') (Join-Path $ProjectRoot 'apps\scraper\services\kufar.py') -Force
Copy-Item (Join-Path $FilesRoot 'apps\scraper\test_kufar_v3.py') (Join-Path $ProjectRoot 'apps\scraper\test_kufar_v3.py') -Force

# Change task default only; preserve all Onliner v4 and av.by task code.
$tasks = [System.IO.File]::ReadAllText($tasksPath)
$tasks = [regex]::Replace($tasks, '(?m)(kufar_category\s*=\s*)5000', '${1}0', 1)
[System.IO.File]::WriteAllText($tasksPath, $tasks, [System.Text.UTF8Encoding]::new($false))

# Change API defaults and reject a parent group before the task is queued.
$views = [System.IO.File]::ReadAllText($viewsPath)
$views = $views.Replace('default=5000, required=False)', 'default=0, required=False)')
$views = $views.Replace('data.get("kufar_category", 5000)', 'data.get("kufar_category", 0)')
if ($views -notmatch 'def validate_kufar_category') {
    $marker = '    onliner_forum_id = serializers.IntegerField(min_value=1, max_value=100000, default=1178, required=False)'
    if (-not $views.Contains($marker)) { throw 'Could not locate serializer insertion point. Restore from backup if needed.' }
    $validator = @'

    def validate_kufar_category(self, value):
        from .services.kufar import KufarScraper
        try:
            KufarScraper.build_search_params(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))
        return value
'@
    $views = $views.Replace($marker, $marker + $validator)
}
[System.IO.File]::WriteAllText($viewsPath, $views, [System.Text.UTF8Encoding]::new($false))

# Set All categories as the default. Parent category IDs are display-only group labels.
$dash = [System.IO.File]::ReadAllText($dashPath)
$dash = $dash.Replace('<option value="0">Все категории · без фильтра — ID 0</option>', '<option value="0" selected>Все категории · без фильтра — ID 0</option>')
$dash = [regex]::Replace($dash, '(<option value="0" selected) selected>', '$1>')
$parentAlternation = '1000|2000|3000|4000|5000|6000|7000|8000|9000|10000|11000|12000|13000|14000'
$dash = [regex]::Replace($dash, '<option value="(' + $parentAlternation + ')"(?=[ >])', '<option value="$1" disabled')
$dash = [regex]::Replace($dash, '<option value="(' + $parentAlternation + ')" disabled selected>', '<option value="$1" disabled>')
$dash = $dash.Replace('В парсер будет передана категория «Техника и электроника (все)», ID 5000.', 'По умолчанию собираются объявления всех категорий. Для фильтра выберите конечную подкатегорию; родительские группы недоступны для выбора.')
[System.IO.File]::WriteAllText($dashPath, $dash, [System.Text.UTF8Encoding]::new($false))

Write-Host ''
Write-Host 'Kufar category selection fix v2 installed.'
Write-Host 'Default is All categories (ID 0); parent groups are disabled.'
Write-Host 'Leaf categories continue to use the Kufar API cat parameter.'
Write-Host 'Onliner and av.by parser implementations were not changed.'
Write-Host "Backup folder: $backup"
Write-Host 'No database migrations, no scraping tasks, no listings, and no risk assessments were changed.'
