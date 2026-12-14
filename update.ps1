param(
    [switch]$SkipPull,
    [switch]$SkipPip
)

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupDir = Join-Path (Join-Path $RootDir "backups") $Stamp

Write-Host "=== Job Pilot Safe Updater ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

foreach ($item in @("candidate_profile.json", "applied_jobs.json", "logs")) {
    $src = Join-Path $RootDir $item
    if (Test-Path $src) {
        $dst = Join-Path $BackupDir $item
        Copy-Item -Path $src -Destination $dst -Recurse -Force
        Write-Host "[Backup] Saved $item -> $dst"
    }
}

$ProfilesRoot = Join-Path $RootDir "profiles"
if (Test-Path $ProfilesRoot) {
    Get-ChildItem -Path $ProfilesRoot -Directory | ForEach-Object {
        $uDir = $_.FullName
        $uBak = Join-Path (Join-Path $BackupDir "profiles") $_.Name
        foreach ($sub in @("candidate_profile.json", "applied_jobs.json", "logs")) {
            $s = Join-Path $uDir $sub
            if (Test-Path $s) {
                New-Item -ItemType Directory -Force -Path $uBak | Out-Null
                Copy-Item -Path $s -Destination (Join-Path $uBak $sub) -Recurse -Force
            }
        }
    }
}

if (-not $SkipPull) {
    Write-Host "[Git] Running: git pull --ff-only origin main"
    & git -C $RootDir pull --ff-only origin main
    if ($LASTEXITCODE -ne 0) {
        Write-Error "git pull --ff-only origin main failed (exit $LASTEXITCODE). Personal files are safely backed up in $BackupDir."
        exit $LASTEXITCODE
    }
} else {
    Write-Host "[Git] Skipped pull (-SkipPull set)."
}

if (-not $SkipPip) {
    $VenvPy = Join-Path $RootDir ".venv\Scripts\python.exe"
    $PyBin = if (Test-Path $VenvPy) { $VenvPy } else { "python" }
    Write-Host "[Pip] Syncing requirements.txt via $PyBin..."
    & $PyBin -m pip install -r (Join-Path $RootDir "requirements.txt")
    if ($LASTEXITCODE -ne 0) {
        Write-Error "pip install -r requirements.txt failed (exit $LASTEXITCODE)."
        exit $LASTEXITCODE
    }
} else {
    Write-Host "[Pip] Skipped pip sync (-SkipPip set)."
}

Write-Host "Update complete! Snapshot stored at: $BackupDir" -ForegroundColor Green
