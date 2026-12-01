$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$env:PYTHONPATH = Join-Path $root 'src'
Push-Location $root
try {
    python -B -m unittest discover -s tests -v
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
