$ErrorActionPreference = 'Stop'
$runtime = $env:PROBMAKER_PYTHON
if (-not $runtime) {
    $localPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $runtime = if (Test-Path -LiteralPath $localPython) { $localPython } else { 'python' }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    & $runtime -B -X utf8 -m probmaker @args
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
