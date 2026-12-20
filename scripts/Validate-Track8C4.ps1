param(
    [ValidateSet("Preflight", "Smoke", "Historical", "HandleRegression", "Full", "Audit")]
    [string]$Mode = "Preflight",
    [ValidateSet("Simulated", "Real")]
    [string]$Backend = "Simulated",
    [switch]$Resume
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path
if (-not (Test-Path (Join-Path $Root "benchmarks\track8c4\harness.py"))) {
    throw "Unable to resolve repository root from $PSScriptRoot"
}
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

$backendArg = if ($Backend -eq "Real") { "REAL_BAMBU_STUDIO" } else { "SIMULATED" }
$argsList = @("-m", "benchmarks.track8c4.harness", "--mode", $Mode, "--backend", $backendArg)
if ($Resume) {
    $argsList += "--resume"
}

# Real mode never silently substitutes simulation. If Bambu Studio is absent,
# the harness returns DEPENDENCY_UNAVAILABLE. This script never starts a print.
& $Python @argsList
exit $LASTEXITCODE
