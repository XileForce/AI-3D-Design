$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Python virtual environment not found at $Python"
    exit 1
}
& $Python -m studio.workstation --report (Join-Path $Root "reports\track7_workstation.json")
exit $LASTEXITCODE
