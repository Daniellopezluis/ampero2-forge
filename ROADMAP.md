# ampero2-forge — Project Roadmap

A living plan for turning everything built for the **Hotone Ampero II** into polished everyday tools and open-source community releases.

---

## Completed (v0.1 — Verified on Ampero II v1.4.0)
- [x] **Offline `.prst` / TLV Decoder & Encoder** (`preset.py`, `lzo1x.py`) — lossless 3/4/5-scene round-trip.
- [x] **Local Algorithm Catalog** (`alg_db.py`) — auto-loads all 603 amps, cabs, effects, IRs, Clones, and NAM slots from local Hotone Ampero II software.
- [x] **Live USB-MIDI SysEx Engine** (`sysex.py`) — read firmware/presets/IRs/NAMs, create & edit multi-scene patches live (with `SceneNum == SCENE_1` safety), assign footswitches & EXP1 (Auto-OFF Wah / exact-max Patch Volume), upload NAMs, and auto-backup before every write.
- [x] **TONE3000 OAuth PKCE + NAM A2 Converter** (`tone3000.py`, `nam2namb.py`) — search/download A2 captures, convert `.nam` → `.namb`, upload directly to hardware NAM slots.
- [x] **Real-Guitar WDM-KS USB Re-Amp LUFS Auto-Leveler** (`scripts/record_di.py`, `scripts/reamp_leveler.py`) — captures a real dry guitar DI off USB In Ch 7, anchors live to a reference high-gain patch, bypasses Noise Gates in RAM only, and matches clean/rhythm/lead scenes with a hard `-6.0 dBFS` peak ceiling.
- [x] **Live Per-Slot DSP Headroom Checker** (`scripts/dsp_check.py`) — queries firmware telemetry (`0x010a0003`) across all scenes to prevent DSP overload before saving.
- [x] **Versioned Backup & Restore Toolkit** (`tools/backup/`) — SHA-256 verified snapshots, restore checklists, and portable `.zip` archives.
- [x] **AI Tone-Builder Playbook Template** (`skills/ampero2-tone-builder/SKILL.template.md`) — encodes Ampero II v1.4.0 hardware safety rules, dual-core DSP limits, and signal-chain conventions.
- [x] **Public GitHub Release (`v0.1.0` foundation)** — cleaned, privacy-audited, tested with `pytest`, and published at [`Daniellopezluis/ampero2-forge`](https://github.com/Daniellopezluis/ampero2-forge).

---

## Next Milestones

### 1. Expand MCP Server Tools & Cross-Model Support (`v0.2.0`)
*Goal: Bring all standalone script capabilities directly into the MCP server and support Ampero II Stomp & Stage out of the box.*

- [x] Expose remaining hardware tools in `server.py`:
  - `ampero_check_dsp` (live per-slot `0x010a0003` headroom check)
  - `ampero_reamp_level_preset` (real-guitar-DI WDM-KS USB Re-Amp LUFS leveling)
  - `ampero_delete_nam` & `ampero_audit_unused` (find/clean unused NAMs and User IRs)
  - `ampero_set_footswitches` & `ampero_set_exp` (Auto-OFF Wah / exact-max Patch Volume)
  - `ampero_export_backup` (direct USB-MIDI preset dump to `.prst` + SHA-256 `manifest.json` + `.zip` without opening Ampero II Editor)
- [x] Add GitHub Actions CI (`pytest` on every push across Python 3.10 & 3.12).
- [ ] Auto-detect model differences (Ampero II 4-scene vs Stomp 3-scene vs Stage 5-scene; slots per bank; footswitch count) and add detailed setup guides for **Antigravity**, **Claude Desktop**, and **Cursor**.

---

### 2. Standalone Auto-Leveler Utility (`AmperoLeveler.exe`)
*Goal: A simple, standalone Windows executable to level-match any new patch in seconds — no Python or terminal required.*

- **Core workflow:**
  1. Launch `AmperoLeveler.exe`.
  2. Record once (or reuse) your real dry guitar DI off Ampero II USB In Ch 7.
  3. Pick your live reference patch (e.g. your favorite rhythm patch) and target slots to level-match.
  4. Click **Level Match** → auto-backs up each slot, prompts to mute FRFR/monitors, runs zero-strum WDM-KS USB Re-Amping (with RAM-only Noise Gate bypass and `-6.0 dBFS` peak cap), verifies convergence, and saves to flash.
- **Packaging:** Minimal Tkinter / CustomTkinter GUI + CLI flags, packaged as a single `.exe` via **PyInstaller** and distributed via GitHub Releases.

---

### 3. Community Companion Page (GitHub Pages)
*Goal: Publish a clean, friendly landing page so non-developer guitarists can discover and use `ampero2-forge`.*

- **Hosted free on GitHub Pages** (`https://daniellopezluis.github.io/ampero2-forge/`).
- **What it shares:**
  - **One-click downloads** (GitHub Releases): `AmperoLeveler.exe` and `Ampero-Backup-Kit.zip`.
  - **AI Tone-Building Guide:** How to hook up `ampero2-forge` + TONE3000 so an AI assistant can build patches, verify DSP, upload NAM A2 captures, and level-match scenes.
  - **Practical Ampero II Guides:** FOH/FRFR gain-staging (`Line` vs `Instrument`), real-guitar-DI LUFS level-matching explained, dual-core DSP budgeting, and safe SysEx tips.

---

## Suggested Build Order
1. **Expand MCP tools & add GitHub Actions CI (`v0.2.0`)** *(makes the repo immediately useful to any Ampero II owner)*.
2. **Build & package `AmperoLeveler.exe`** *(everyday utility + flagship GitHub Release download)*.
3. **Launch the GitHub Pages companion site** *(links directly to `AmperoLeveler.exe`, backup kit, and `ampero2-forge` docs)*.
