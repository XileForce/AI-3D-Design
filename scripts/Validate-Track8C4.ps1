param(
    [ValidateSet("Preflight", "Smoke", "Historical", "HandleRegression", "Full", "Audit")]
    [string]$Mode = "Preflight",
    [switch]$Resume
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

$argsList = @("-m", "benchmarks.track8c4.dry_run", "--mode", $Mode)
if ($Resume) {
    $argsList += "--resume"
}

# Cloud and missing-slicer environments stay on the dry-run pathway.
# Workstation qualification with Bambu Studio belongs to Track 8C.4 execution
# on the H2D machine and is not claimed by this script when the slicer is absent.
& $Python @argsList
exit $LASTEXITCODE
