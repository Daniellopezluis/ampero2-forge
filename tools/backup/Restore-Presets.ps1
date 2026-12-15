[CmdletBinding()]
param(
    [string]$Snapshot = "",
    [string]$SnapshotsDir = "",
    [string]$RestoreDir = "",
    [string]$Slot = "",
    [switch]$IncludeLibrary,
    [switch]$NoOpen
)

$ErrorActionPreference = "Stop"

$scriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $SnapshotsDir) { $SnapshotsDir = Join-Path $scriptRoot "_snapshots" }
if (-not $RestoreDir)   { $RestoreDir = Join-Path $scriptRoot "_restore" }

if (-not (Test-Path $SnapshotsDir)) {
    Write-Host "No snapshots folder found at: $SnapshotsDir" -ForegroundColor Red
    Write-Host "Run Backup-Presets.ps1 first to create a backup." -ForegroundColor Yellow
    exit 1
}

$snapshots = @(Get-ChildItem -Path $SnapshotsDir -Directory | Sort-Object Name -Descending)
if ($snapshots.Count -eq 0) {
    Write-Host "No snapshots found in: $SnapshotsDir" -ForegroundColor Yellow
    exit 1
}

$selectedDir = $null

if ($Snapshot -eq "latest") {
    $selectedDir = $snapshots[0]
} elseif ($Snapshot) {
    $selectedDir = $snapshots | Where-Object { $_.Name -eq $Snapshot } | Select-Object -First 1
    if (-not $selectedDir) {
        Write-Host "Snapshot '$Snapshot' not found." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "Available Ampero II Backup Snapshots:" -ForegroundColor Cyan
    Write-Host ""
    for ($i = 0; $i -lt $snapshots.Count; $i++) {
        $snap = $snapshots[$i]
        $mPath = Join-Path $snap.FullName "manifest.json"
        $info = ""
        if (Test-Path $mPath) {
            $m = Get-Content -Path $mPath -Raw | ConvertFrom-Json
            $info = "$($m.Counts.Presets) preset(s), $($m.Counts.Captures) capture(s), $($m.Counts.IRs) IR(s), $($m.Counts.NAMs) NAM(s)"
            if ($m.Note) { $info += " - Note: $($m.Note)" }
        }
        $marker = if ($i -eq 0) { " (latest)" } else { "" }
        Write-Host ("  [{0}] {1}{2}  -- {3}" -f ($i + 1), $snap.Name, $marker, $info)
    }
    Write-Host ""
    $choice = Read-Host "Enter snapshot number to restore (press Enter for latest [1])"
    if ([string]::IsNullOrWhiteSpace($choice)) {
        $selectedDir = $snapshots[0]
    } else {
        $idx = 0
        if ([int]::TryParse($choice, [ref]$idx) -and $idx -ge 1 -and $idx -le $snapshots.Count) {
            $selectedDir = $snapshots[$idx - 1]
        } else {
            Write-Host "Invalid selection." -ForegroundColor Red
            exit 1
        }
    }
}

$manifestPath = Join-Path $selectedDir.FullName "manifest.json"
if (-not (Test-Path $manifestPath)) {
    Write-Host "Manifest missing in snapshot: $($selectedDir.FullName)" -ForegroundColor Red
    exit 1
}

$manifest = Get-Content -Path $manifestPath -Raw | ConvertFrom-Json

# Select files to verify & stage
$targetFiles = @($manifest.Files)
if ($Slot) {
    $targetFiles = @($manifest.Files | Where-Object { $_.Slots -contains $Slot })
    if ($targetFiles.Count -eq 0) {
        Write-Host "No files found for slot '$Slot' in snapshot $($manifest.SnapshotId)." -ForegroundColor Yellow
        exit 1
    }
} elseif (-not $IncludeLibrary) {
    $targetFiles = @($manifest.Files)
}

# Verify SHA-256 integrity of every file before staging
Write-Host ""
Write-Host "Verifying integrity of snapshot $($manifest.SnapshotId)..." -ForegroundColor Cyan
$errors = @()
foreach ($entry in $targetFiles) {
    $rel = if ($entry.RelativePath) { $entry.RelativePath } else { "files\$($entry.FileName)" }
    $srcPath = Join-Path $selectedDir.FullName $rel
    if (-not (Test-Path -LiteralPath $srcPath)) {
        $errors += "MISSING: $rel"
        continue
    }
    $actualHash = (Get-FileHash -LiteralPath $srcPath -Algorithm SHA256).Hash
    if ($actualHash -ne $entry.Sha256) {
        $errors += "CORRUPTED (checksum mismatch): $rel"
    }
}

if ($errors.Count -gt 0) {
    Write-Host "Integrity check FAILED:" -ForegroundColor Red
    foreach ($e in $errors) { Write-Host "  - $e" -ForegroundColor Red }
    exit 1
}
Write-Host "All $($targetFiles.Count) file(s) passed SHA-256 verification." -ForegroundColor Green

# Prepare clean restore staging folder
if (Test-Path $RestoreDir) {
    Get-ChildItem -Path $RestoreDir -Force | Remove-Item -Recurse -Force
} else {
    New-Item -ItemType Directory -Path $RestoreDir | Out-Null
}

foreach ($entry in $targetFiles) {
    $rel = if ($entry.RelativePath) { $entry.RelativePath } else { "files\$($entry.FileName)" }
    $srcPath = Join-Path $selectedDir.FullName $rel
    if ($entry.Category -eq "Library") {
        $destPath = Join-Path $RestoreDir $rel
    } else {
        $destPath = Join-Path $RestoreDir $entry.FileName
    }
    $destParent = Split-Path -Parent $destPath
    if (-not (Test-Path -LiteralPath $destParent)) {
        New-Item -ItemType Directory -Path $destParent -Force | Out-Null
    }
    Copy-Item -LiteralPath $srcPath -Destination $destPath -Force
}

# Generate restore checklist
$checklist = @()
$checklist += "============================================================"
$checklist += " Hotone Ampero II - Restore Checklist"
$checklist += "============================================================"
$checklist += "Restored From Snapshot : $($manifest.SnapshotId) (Created $($manifest.CreatedAt))"
$checklist += "Staged Folder          : $RestoreDir"
$checklist += ""
$checklist += "HOW TO RESTORE IN AMPERO II EDITOR:"
$checklist += "  1. Connect your Ampero II via USB and open Ampero II Editor."
$checklist += "  2. If your pedal was factory-reset, first re-import your custom User IRs"
$checklist += "     from '_restore\library\IR\' into their original User IR slots."
$checklist += "  3. Keep the .clo files in this '_restore\' folder alongside the .prst files."
$checklist += "  4. For each slot below, select the target slot in Ampero II Editor,"
$checklist += "     right-click -> Import (or drag & drop the .prst file from this folder)."
$checklist += "  5. All original .nam source files are also backed up in '_restore\library\'."
$checklist += ""
$checklist += "SLOT-BY-SLOT CHECKLIST:"

$presets = @($targetFiles | Where-Object { $_.Type -eq "Preset" } | Sort-Object { if ($_.Slots.Count -gt 0) { $_.Slots[0] } else { "ZZZ" } }, FileName)
$captures = @($targetFiles | Where-Object { $_.Type -eq "Capture" })

foreach ($p in $presets) {
    $slotLabel = if ($p.Slots.Count -gt 0) { $p.Slots[0] } else { "Unmapped" }
    $checklist += "  [ ] Slot $slotLabel -> $($p.FileName)"
    if ($p.Slots.Count -gt 0) {
        $paired = @($captures | Where-Object { $_.Slots -contains $slotLabel })
        foreach ($cap in $paired) {
            $checklist += "        Capture: $($cap.FileName)"
        }
    }
}

$checklistPath = Join-Path $RestoreDir "RESTORE-CHECKLIST.txt"
$checklist | Set-Content -Path $checklistPath -Encoding UTF8

Write-Host ""
Write-Host "Restore files staged cleanly in: $RestoreDir" -ForegroundColor Green
Write-Host "Checklist written to: $checklistPath" -ForegroundColor Cyan
Write-Host "Staged $($presets.Count) preset(s), $($captures.Count) capture(s), plus library\ folder." -ForegroundColor Cyan

if (-not $NoOpen) {
    Start-Process explorer.exe $RestoreDir
}
