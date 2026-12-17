param(
    [ValidateSet("Preflight", "Smoke", "AcquireMissingEvidence", "Full", "Audit")]
    [string]$Mode = "Preflight",
    [switch]$Resume
)
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Python virtual environment not found at $Python"
    exit 2
}
$ModeArg = $Mode.ToLower()
$args = @("-m", "benchmarks.track7e.harness", "--mode", $ModeArg, "--report", (Join-Path $Root "reports\track7e_workstation.json"))
if ($Resume) { $args += "--resume" }
& $Python @args
exit $LASTEXITCODE
