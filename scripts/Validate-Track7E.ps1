param(
    [ValidateSet("Preflight", "Smoke", "AcquireMissingEvidence", "Full", "Audit")]
    [string]$Mode = "Preflight",
    [switch]$Resume,
    [string]$Report,
    [string]$AuditInput
)
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Python virtual environment not found at $Python"
    exit 2
}
$ModeArg = $Mode.ToLower()
if (-not $Report) { $Report = Join-Path $Root "reports\track7e_workstation.json" }
$HarnessArgs = @("-m", "benchmarks.track7e.harness", "--mode", $ModeArg, "--report", [IO.Path]::GetFullPath($Report))
if ($Resume) { $HarnessArgs += "--resume" }
if ($AuditInput) { $HarnessArgs += @("--audit-input", [IO.Path]::GetFullPath($AuditInput)) }
Push-Location $Root
try {
    & $Python @HarnessArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
