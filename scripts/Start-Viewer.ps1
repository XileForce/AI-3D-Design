param(
    [Parameter(Mandatory = $true)]
    [string]$Project
)

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
& $Python -m studio.cli view $Project
exit $LASTEXITCODE
