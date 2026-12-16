param(
    [ValidateSet("Preflight", "Smoke", "Full")]
    [string]$Mode = "Preflight",
    [switch]$Resume
)
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Python virtual environment not found at $Python"
    exit 2
}
$args = @("-m", "studio.workstation", "--mode", $Mode.ToLower(), "--report", (Join-Path $Root "reports\track7_workstation.json"))
if ($Resume) { $args += "--resume" }
& $Python @args
exit $LASTEXITCODE
