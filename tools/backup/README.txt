Hotone Ampero II - Custom Preset Backup & Restore
=================================================

HOW TO BACK UP (ONLY YOUR CUSTOM PRESETS):
1. Copy the scripts in this folder into your local Ampero Backup folder
   (e.g., %USERPROFILE%\Documents\Ampero\Backup).
2. Connect your Ampero II via USB and open Ampero II Editor.
3. Select ONLY the custom presets you created (Ctrl+Click or Shift+Click).
4. Right-click -> Export, and save them into that folder
   (overwrite existing .prst / .clo files if prompted).
5. Double-click "Run-Backup.bat".
   - Creates a timestamped snapshot in "_snapshots\<timestamp>\"
   - Generates a portable .zip archive in "_snapshots\<timestamp>.zip"
   - Records SHA-256 checksums, preset-to-capture pairings, and changes since the last backup
   - Skips creating a duplicate snapshot if nothing changed

HOW TO RESTORE (IN CASE OF FAILURE):
1. Double-click "Run-Restore.bat".
2. Pick a snapshot (or press Enter for the latest).
3. The script verifies SHA-256 checksums of every file, copies them into "_restore\",
   writes a slot-by-slot "RESTORE-CHECKLIST.txt", and opens "_restore\" in Explorer.
4. In Ampero II Editor, select each target slot and import (or drag & drop)
   the matching .prst file (and .clo capture if prompted) from "_restore\".

OPTIONAL - AUTOMATIC COPY TO ONEDRIVE / USB DRIVE:
Create a file named "backup-config.json" in your backup folder with:
{
  "ExternalCopyDir": "C:\\Users\\<YourName>\\OneDrive\\AmperoBackups"
}
Every time you run a backup, the .zip archive will also be copied there automatically.

ADVANCED CLI USAGE (PowerShell):
- Add a note to a backup:
    .\Backup-Presets.ps1 -Note "Before gig"
- Force a snapshot even if no files changed:
    .\Backup-Presets.ps1 -Force
- Stage only one slot for restore (e.g. A40-1):
    .\Restore-Presets.ps1 -Snapshot latest -Slot A40-1
