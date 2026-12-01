param(
    [switch]$CliOnly,
    [switch]$AppOnly
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$src = Join-Path $root 'src'
$dist = Join-Path $root 'dist'
$work = Join-Path $root 'build\pyinstaller'
New-Item -ItemType Directory -Force -Path $dist, $work | Out-Null
$env:PYTHONPATH = $src
if (-not $AppOnly) {
    $specCli = Join-Path $work 'spec-cli'
    New-Item -ItemType Directory -Force -Path $specCli | Out-Null
    python -m PyInstaller --noconfirm --onefile --console --paths $src `
        --name iMars_D300_CLI --distpath $dist --workpath (Join-Path $work 'cli') `
        --specpath $specCli (Join-Path $src 'imars_power_cli.py')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if (-not $CliOnly) {
    $specApp = Join-Path $work 'spec-app'
    New-Item -ItemType Directory -Force -Path $specApp | Out-Null
    python -m PyInstaller --noconfirm --onefile --windowed --paths $src `
        --name iMars_D300_Power --distpath $dist --workpath (Join-Path $work 'app') `
        --specpath $specApp (Join-Path $src 'imars_power_app.py')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
Write-Host "Built artefacts in $dist"
