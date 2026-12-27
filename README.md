# ampero2-forge

An unofficial open-source **toolkit & Model Context Protocol (MCP) server** for **Hotone Ampero II** pedalboards — combining live USB-MIDI SysEx preset creation/editing, NAM A2 conversion & TONE3000 downloads, real-guitar WDM-KS USB Re-Amp LUFS auto-leveling, live per-slot DSP headroom checks, SHA-256 PowerShell backups, and AI tone-building workflows (Antigravity, Claude, Cursor, etc.).

> **Disclaimer:** Unofficial community project, not affiliated with or endorsed by Hotone Audio. Always keep a backup of your presets (the MCP server also automatically saves a pre-write `.prst` backup before modifying any slot).

## Features
- **Preset Decoding & Encoding (`.prst` & live TLV):** Supports 3-scene (Stomp), 4-scene (Ampero II), and 5-scene (Stage) presets with lossless round-trip serialization.
- **Local Algorithm Catalog:** Automatically loads Hotone's `v*_alg_data.json` from your local Ampero II Editor installation (500+ amps, cabs, drives, delays, reverbs, EQs, IRs, Clones, NAMs with parameter ranges & defaults).
- **Direct Pedalboard Interaction (USB-MIDI SysEx):**
  - Read firmware version, preset list, live preset contents, User IR slot names, and NAM slot names.
  - Edit existing presets or create brand-new patches from scratch and push them directly to the pedalboard (with automatic pre-write `.prst` backups).
  - Convert `.nam` files to `.namb` and upload directly to NAM slots 1–30.
- **TONE3000 Integration:** OAuth PKCE login + search, trending feeds, and `.nam` capture downloads.
- **Real-Guitar WDM-KS USB Re-Amp LUFS Leveler (`scripts/`):** Record your own dry guitar DI off Ampero II USB In Ch 7, calibrate live against any reference patch, and level-match clean/rhythm/lead scenes with a strict `-6.0 dBFS` peak ceiling.
- **Live Per-Slot DSP Headroom Checker (`scripts/dsp_check.py`):** Queries firmware telemetry (`0x010a0003`) to verify zero DSP overload before saving patches.
- **Live Stage Monitor PWA (`docs/`):** Zero-install terminal-style WebMIDI stage companion for Android (Chrome) and Desktop over USB-C — auto-connects on launch, highlights Active / Prev / Next patches, live Scenes 1–4, and active effect blocks, with Wake Lock & offline PWA support.
- **Versioned PowerShell Backup & Restore Kit (`tools/backup/`):** SHA-256 verified snapshots and portable `.zip` archives for Windows.
- **AI Tone-Builder Playbook Template (`skills/ampero2-tone-builder/SKILL.template.md`):** Ready-to-customize skill encoding Ampero II v1.4.0 hardware safety rules and signal-chain conventions.

## Quick Setup
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[audio]"
```

### MCP Client Configuration
Add to your MCP client config (Antigravity, Claude Desktop, Cursor, etc.):
```json
{
  "mcpServers": {
    "ampero2": {
      "command": "<path-to-ampero2-forge>\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ampero2_mcp.server"]
    }
  }
}
```

> **Windows Note:** USB-MIDI ports on Windows are single-client. Close the official Ampero II Editor while using `ampero2-forge` to talk directly to the pedalboard.

## License & Attributions
MIT License — see [LICENSE](LICENSE).
- LZO1X-1 and SysEx/TLV protocol research derived from [`dtnprt/ampero2-com-re`](https://github.com/dtnprt/ampero2-com-re) (MIT).
- `.nam` → `.namb` conversion derived from [`tone-3000/nam-binary-loader`](https://github.com/tone-3000/nam-binary-loader) (MIT).
