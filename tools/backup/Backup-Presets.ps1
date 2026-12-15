[CmdletBinding()]
param(
    [string]$SourceDir = "",
    [string]$LibraryRoot = "",
    [string]$SnapshotsDir = "",
    [string]$Note = "",
    [string]$ExternalCopyDir = "",
    [switch]$SkipLibrary,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$scriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $SourceDir)    { $SourceDir = $scriptRoot }
if (-not $LibraryRoot)  { $LibraryRoot = Split-Path -Parent $scriptRoot }
if (-not $SnapshotsDir) { $SnapshotsDir = Join-Path $scriptRoot "_snapshots" }

# Load optional config (e.g., ExternalCopyDir for OneDrive/USB sync)
$configPath = Join-Path $scriptRoot "backup-config.json"
if (-not $ExternalCopyDir -and (Test-Path $configPath)) {
    try {
        $cfg = Get-Content -Path $configPath -Raw | ConvertFrom-Json
        if ($cfg.ExternalCopyDir) {
            $ExternalCopyDir = $cfg.ExternalCopyDir
        }
    } catch {
        Write-Warning "Could not parse backup-config.json: $_"
    }
}

$presetExtensions = @(".prst", ".clo", ".tone", ".wav")

# 1. Collect exported presets & clones from SourceDir (top-level only)
$exportedFiles = @(Get-ChildItem -Path $SourceDir -File | Where-Object {
    $presetExtensions -contains $_.Extension.ToLowerInvariant()
} | Sort-Object Name)

if ($exportedFiles.Count -eq 0) {
    Write-Host "No Ampero II files (.prst, .clo, .tone, .wav) found in: $SourceDir" -ForegroundColor Yellow
    Write-Host "Export your custom presets from Ampero II Editor into this folder first, then re-run." -ForegroundColor Yellow
    exit 1
}

# 2. Collect IR (.wav) and NAM (.nam) library files from LibraryRoot (excluding SourceDir)
$libraryFiles = @()
if (-not $SkipLibrary -and (Test-Path $LibraryRoot)) {
    $sourceFull = [System.IO.Path]::GetFullPath($SourceDir).TrimEnd('\') + '\'
    $libraryFiles = @(Get-ChildItem -Path $LibraryRoot -Recurse -File -Include *.wav, *.nam -ErrorAction SilentlyContinue | Where-Object {
        -not $_.FullName.StartsWith($sourceFull, [System.StringComparison]::OrdinalIgnoreCase)
    } | Sort-Object FullName)
}

if (-not (Test-Path $SnapshotsDir)) {
    New-Item -ItemType Directory -Path $SnapshotsDir | Out-Null
}

# Build unified file inventory with SHA-256 checksums
$currentFiles = @()

foreach ($file in $exportedFiles) {
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
    $ext = $file.Extension.ToLowerInvariant()
    $slots = @()
    $presetName = $null
    $fileType = switch ($ext) {
        ".prst" { "Preset" }
        ".clo"  { "Capture" }
        ".tone" { "Capture" }
        ".wav"  { "IR" }
        default { "Other" }
    }

    if ($ext -eq ".prst" -and $file.Name -match '^([A-Za-z0-9]+-\d+)-(.+)\.prst$') {
        $slots = @($Matches[1].Trim())
        $presetName = $Matches[2].Trim()
    } elseif (($ext -eq ".clo" -or $ext -eq ".tone") -and $file.Name -match '\(([^)]+)\)') {
        # Handle single or multiple space-separated slots, e.g. "( A36-2 A36-3 )"
        $slots = @($Matches[1].Trim() -split '\s+' | Where-Object { $_ })
    }

    $currentFiles += [PSCustomObject]@{
        RelativePath  = "files\$($file.Name)"
        SourcePath    = $file.FullName
        FileName      = $file.Name
        Category      = "Export"
        Type          = $fileType
        Slots         = $slots
        PresetName    = $presetName
        SizeBytes     = $file.Length
        LastWriteTime = $file.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss")
        Sha256        = $hash
    }
}

$libRootNorm = [System.IO.Path]::GetFullPath($LibraryRoot).TrimEnd('\') + '\'
foreach ($file in $libraryFiles) {
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
    $ext = $file.Extension.ToLowerInvariant()
    $relFromLib = $file.FullName.Substring($libRootNorm.Length)
    $fileType = if ($ext -eq ".wav") { "LibraryIR" } else { "LibraryNAM" }

    $currentFiles += [PSCustomObject]@{
        RelativePath  = "library\$relFromLib"
        SourcePath    = $file.FullName
        FileName      = $file.Name
        Category      = "Library"
        Type          = $fileType
        Slots         = @()
        PresetName    = $null
        SizeBytes     = $file.Length
        LastWriteTime = $file.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss")
        Sha256        = $hash
    }
}

# Compare with latest previous snapshot (if any)
$prevSnapshots = @(Get-ChildItem -Path $SnapshotsDir -Directory | Sort-Object Name -Descending)
$added = @()
$modified = @()
$removed = @()
$prevSnapshotName = $null

if ($prevSnapshots.Count -gt 0) {
    $latestPrev = $prevSnapshots[0]
    $prevManifestPath = Join-Path $latestPrev.FullName "manifest.json"
    if (Test-Path $prevManifestPath) {
        $prevSnapshotName = $latestPrev.Name
        $prevManifest = Get-Content -Path $prevManifestPath -Raw | ConvertFrom-Json
        $prevMap = @{}
        foreach ($pf in $prevManifest.Files) {
            $key = if ($pf.RelativePath) { $pf.RelativePath } else { "files\$($pf.FileName)" }
            $prevMap[$key] = $pf.Sha256
        }

        $currMap = @{}
        foreach ($cf in $currentFiles) {
            $currMap[$cf.RelativePath] = $cf.Sha256
            if (-not $prevMap.ContainsKey($cf.RelativePath)) {
                $added += $cf.RelativePath
            } elseif ($prevMap[$cf.RelativePath] -ne $cf.Sha256) {
                $modified += $cf.RelativePath
            }
        }

        foreach ($pfKey in $prevMap.Keys) {
            if (-not $currMap.ContainsKey($pfKey)) {
                $removed += $pfKey
            }
        }

        if (-not $Force -and $added.Count -eq 0 -and $modified.Count -eq 0 -and $removed.Count -eq 0) {
            Write-Host "No changes detected since last snapshot ($prevSnapshotName)." -ForegroundColor Green
            Write-Host "Use -Force to create a snapshot anyway." -ForegroundColor DarkGray
            exit 0
        }
    }
} else {
    $added = @($currentFiles | ForEach-Object { $_.RelativePath })
}

# Create new snapshot directory and copy files
$timestamp = Get-Date -Format "yyyy-MM-dd_HH-mm-ss"
$snapshotDir = Join-Path $SnapshotsDir $timestamp
New-Item -ItemType Directory -Path $snapshotDir -Force | Out-Null

foreach ($item in $currentFiles) {
    $destPath = Join-Path $snapshotDir $item.RelativePath
    $destParent = Split-Path -Parent $destPath
    if (-not (Test-Path -LiteralPath $destParent)) {
        New-Item -ItemType Directory -Path $destParent -Force | Out-Null
    }
    Copy-Item -LiteralPath $item.SourcePath -Destination $destPath -Force
}

$presetCount  = @($currentFiles | Where-Object { $_.Type -eq "Preset" }).Count
$captureCount = @($currentFiles | Where-Object { $_.Type -eq "Capture" }).Count
$irCount      = @($currentFiles | Where-Object { $_.Type -eq "IR" -or $_.Type -eq "LibraryIR" }).Count
$namCount     = @($currentFiles | Where-Object { $_.Type -eq "LibraryNAM" }).Count

# Strip SourcePath from manifest to keep it clean and portable
$manifestFiles = @($currentFiles | ForEach-Object {
    [PSCustomObject]@{
        RelativePath  = $_.RelativePath
        FileName      = $_.FileName
        Category      = $_.Category
        Type          = $_.Type
        Slots         = $_.Slots
        PresetName    = $_.PresetName
        SizeBytes     = $_.SizeBytes
        LastWriteTime = $_.LastWriteTime
        Sha256        = $_.Sha256
    }
})

$manifest = [PSCustomObject]@{
    SnapshotId       = $timestamp
    CreatedAt        = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    Device           = "Hotone Ampero II"
    Note             = $Note
    PreviousSnapshot = $prevSnapshotName
    Counts           = [PSCustomObject]@{
        Presets  = $presetCount
        Captures = $captureCount
        IRs      = $irCount
        NAMs     = $namCount
        Total    = $currentFiles.Count
    }
    Changes          = [PSCustomObject]@{
        Added    = $added
        Modified = $modified
        Removed  = $removed
    }
    Files            = $manifestFiles
}

$manifestPath = Join-Path $snapshotDir "manifest.json"
$manifest | ConvertTo-Json -Depth 6 | Set-Content -Path $manifestPath -Encoding UTF8

# Build human-readable summary
$summaryLines = @()
$summaryLines += "============================================================"
$summaryLines += " Hotone Ampero II - Custom Preset + Library Backup Snapshot"
$summaryLines += "============================================================"
$summaryLines += "Snapshot ID : $timestamp"
$summaryLines += "Created At  : $($manifest.CreatedAt)"
if ($Note) { $summaryLines += "Note        : $Note" }
$summaryLines += "Counts      : $presetCount preset(s), $captureCount capture(s), $irCount IR(s), $namCount NAM(s)"
$summaryLines += ""
$summaryLines += "PRESET SLOT MAP:"

$presets = @($manifestFiles | Where-Object { $_.Type -eq "Preset" } | Sort-Object { if ($_.Slots.Count -gt 0) { $_.Slots[0] } else { "ZZZ" } }, FileName)
$captures = @($manifestFiles | Where-Object { $_.Type -eq "Capture" })

foreach ($p in $presets) {
    $slotLabel = if ($p.Slots.Count -gt 0) { $p.Slots[0] } else { "Unmapped" }
    $summaryLines += "  [$slotLabel] $($p.FileName)"
    if ($p.Slots.Count -gt 0) {
        $paired = @($captures | Where-Object { $_.Slots -contains $slotLabel })
        foreach ($cap in $paired) {
            $summaryLines += "      + Capture: $($cap.FileName)"
        }
    }
}

$allPresetSlots = @($presets | ForEach-Object { $_.Slots })
$unpairedCaptures = @($captures | Where-Object {
    $capSlots = $_.Slots
    if (-not $capSlots -or $capSlots.Count -eq 0) { return $true }
    $hasMatch = $false
    foreach ($s in $capSlots) { if ($allPresetSlots -contains $s) { $hasMatch = $true } }
    -not $hasMatch
})
if ($unpairedCaptures.Count -gt 0) {
    $summaryLines += ""
    $summaryLines += "UNPAIRED CAPTURES:"
    foreach ($u in $unpairedCaptures) {
        $summaryLines += "  - $($u.FileName)"
    }
}

$summaryLines += ""
$summaryLines += "BUNDLED LIBRARY ASSETS:"
$summaryLines += "  IRs (.wav) : $irCount file(s)"
$summaryLines += "  NAM (.nam) : $namCount file(s)"

$summaryLines += ""
$summaryLines += "CHANGES SINCE PREVIOUS SNAPSHOT ($prevSnapshotName):"
$summaryLines += "  +$($added.Count) added, ~$($modified.Count) modified, -$($removed.Count) removed"

$summaryPath = Join-Path $snapshotDir "SUMMARY.txt"
$summaryLines | Set-Content -Path $summaryPath -Encoding UTF8

# Create portable ZIP archive
$zipPath = Join-Path $SnapshotsDir "$timestamp.zip"
Compress-Archive -Path (Join-Path $snapshotDir "*") -DestinationPath $zipPath -Force
$zipSizeMB = [math]::Round((Get-Item $zipPath).Length / 1MB, 2)

# Optional off-machine / cloud copy
if ($ExternalCopyDir) {
    if (Test-Path $ExternalCopyDir) {
        Copy-Item -Path $zipPath -Destination (Join-Path $ExternalCopyDir "$timestamp.zip") -Force
        Write-Host "Copied archive to external location: $ExternalCopyDir" -ForegroundColor Cyan
    } else {
        Write-Warning "ExternalCopyDir does not exist (skipping copy): $ExternalCopyDir"
    }
}

Write-Host ""
Write-Host "Backup snapshot created successfully!" -ForegroundColor Green
Write-Host "  Snapshot : $snapshotDir"
Write-Host "  Archive  : $zipPath ($zipSizeMB MB)"
Write-Host "  Contents : $presetCount preset(s), $captureCount capture(s), $irCount IR(s), $namCount NAM(s)"
Write-Host "  Changes  : +$($added.Count) added, ~$($modified.Count) modified, -$($removed.Count) removed"
