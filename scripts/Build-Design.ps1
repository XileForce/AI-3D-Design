param(
    [Parameter(Mandatory = $true)]
    [string]$Project,
    [ValidateSet("draft", "final")]
    [string]$Quality = "final",
    [switch]$Force
)

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Arguments = @("-m", "studio.cli", "build", $Project, "--quality", $Quality)
if ($Force) { $Arguments += "--force" }
& $Python @Arguments
exit $LASTEXITCODE
