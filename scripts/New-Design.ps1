param(
    [Parameter(Mandatory = $true)]
    [string]$Name
)

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
& $Python -m studio.cli new $Name
exit $LASTEXITCODE
