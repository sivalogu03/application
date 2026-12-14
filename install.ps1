param(
    [switch]$SkipSetup,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$SetupArgs
)

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$VenvDir = Join-Path $RootDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "=== Job Application Autopilot Installer ===" -ForegroundColor Cyan

if (-not (Test-Path $VenvPython)) {
    $BasePy = Get-Command python -ErrorAction SilentlyContinue
    if (-not $BasePy) { $BasePy = Get-Command py -ErrorAction SilentlyContinue }
    if (-not $BasePy) {
        Write-Error "Python 3.10+ not found on PATH. Install Python first."
        exit 1
    }
    Write-Host "[1/4] Creating virtual environment at $VenvDir..."
    if ($BasePy.Name -eq "py.exe") {
        & py -3 -m venv $VenvDir
    } else {
        & $BasePy.Source -m venv $VenvDir
    }
} else {
    Write-Host "[1/4] Reusing existing virtual environment at $VenvDir."
}

Write-Host "[2/4] Installing Python dependencies from requirements.txt..."
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $RootDir "requirements.txt")

Write-Host "[3/4] Installing Playwright Chromium runtime..."
& $VenvPython -m playwright install chromium

if (-not $SkipSetup) {
    Write-Host "[4/4] Launching interactive .\setup wizard..."
    & (Join-Path $RootDir "setup.ps1") @SetupArgs
} else {
    Write-Host "[4/4] Skipped setup (-SkipSetup set). Run .\setup when ready."
}
