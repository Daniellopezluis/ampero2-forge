# ampero2-forge — Project Roadmap

A living plan for turning everything we built for the **Hotone Ampero II** into polished personal tools and open-source community releases.

---

## What's Already Working (v0.1 — Verified on Ampero II v1.4.0)
- [x] **Offline `.prst` / TLV Decoder & Encoder** (`preset.py`, `lzo1x.py`) — lossless 3/4/5-scene round-trip, verified on 37 real presets.
- [x] **Local Algorithm Catalog** (`alg_db.py`) — auto-loads all 603 amps, cabs, effects, IRs, Clones, and NAM slots from local Hotone software.
- [x] **Live USB-MIDI SysEx Engine** (`sysex.py`) — read firmware/presets/IRs/NAMs, create & edit multi-scene patches live (with `SceneNum == SCENE_1` safety), assign footswitches & EXP1, delete/upload NAMs, and auto-backup before every write.
- [x] **TONE3000 OAuth PKCE + NAM A2 Converter** (`tone3000.py`, `nam2namb.py`) — search/download A2 captures, convert `.nam` → `.namb`, upload directly to hardware NAM slots.
- [x] **Zero-Strum USB Re-Amp LUFS Auto-Leveler** — WDM-KS 8-channel audio re-amping + ITU-R BS.1770-4 LUFS metering (leveled all 34 custom presets / 74 scenes to `-25.2 LUFS`, `+2.5 dB` for Solo).
- [x] **Versioned Backup & Restore Scripts** (`Backup-Presets.ps1`, `Restore-Presets.ps1`) — SHA-256 verified snapshots + portable `.zip` archives.
- [x] **Personalized Tone-Builder Skill** (`~/.gemini/config/skills/ampero2-tone-builder/SKILL.md`) — encodes rig profile (FOH + FRFR108 MK2, Les Paul Studio Modern, PRS NF53, footswitch & EXP conventions).

---

## Planned Milestones

### 1. Standalone Auto-Leveler Utility (`AmperoLeveler.exe`)
*Goal: A simple, standalone Windows executable to level-match any new patch in seconds—no Python or terminal required.*

- **Core workflow:**
  1. Launch `AmperoLeveler.exe` (or right-click / CLI shortcut).
  2. Set or reuse your saved **Baseline Target LUFS** (e.g., `-25.2 LUFS` anchored to `A38-1`, with configurable Solo/Lead boost like `+2.5 dB`).
  3. Pick a single new preset (e.g. `A45-3`) or a bank range (`A33-1..A45-4`).
  4. Click **Level Match** → auto-backs up the slot, runs zero-strum WDM-KS USB Re-Amping (with RAM-only Noise Gate bypass), adjusts `NAM Output` / `Scene Volume`, verifies convergence, and saves to flash.
- **Features to include:**
  - Bundled neutral guitar DI test clip (plus option to record/use your own Les Paul / PRS DI `.wav`).
  - Mute-warning prompt before re-amp playback starts.
  - Clean minimal GUI (Tkinter / CustomTkinter) + CLI flags.
  - Packaged as a single `.exe` via **PyInstaller** and published via GitHub Releases.

---

### 2. Make `ampero2-mcp` Public-Ready & Publish to GitHub
*Goal: Package `ampero2-mcp` so any Ampero II / Stomp / Stage owner can install and connect it to Antigravity, Claude Desktop, or Cursor in under 5 minutes.*

- **Hardware & cross-model polish:**
  - Auto-detect model differences (Ampero II 4-scene vs Stomp 3-scene vs Stage 5-scene; slots per bank; footswitch count).
  - Add missing MCP tools to `server.py`:
    - `ampero_delete_nam` (remove unused NAM slots)
    - `ampero_audit_unused` (find unused NAMs, User IRs, and `.clo` Clones)
    - `ampero_reamp_level_preset` (zero-strum LUFS leveling directly via MCP)
    - `ampero_set_footswitches` & `ampero_set_exp`
    - `ampero_export_backup` (direct SysEx preset dump to `.prst` without opening Ampero II Editor)
- **Packaging & docs:**
  - Remove any hardcoded user paths (use configurable env vars + sensible OS defaults).
  - Write step-by-step setup guides for **Antigravity**, **Claude Desktop**, and **Cursor** (plus `uvx` / `pip` install).
  - Add GitHub Actions CI (`pytest` on every push) and clear safety disclaimers & MIT attributions (`dtnprt/ampero2-com-re`, `tone-3000/nam-binary-loader`).
  - Push to your GitHub repository and tag `v0.1.0` / `v0.2.0`.

---

### 3. Community Companion Page (GitHub Pages)
*Goal: Publish a clean, friendly landing page so non-developer guitarists can discover and use the tools we built.*

- **Hosted free on GitHub Pages** (`https://<your-username>.github.io/ampero2-forge/`).
- **What it shares:**
  - **One-click downloads** (GitHub Releases):
    - `AmperoLeveler.exe` (Zero-strum USB Re-Amp LUFS level-matcher for Ampero II)
    - `Ampero-Backup-Kit.zip` (`Backup-Presets.ps1`, `Restore-Presets.ps1`, `.bat` launchers)
  - **AI Tone-Building Guide:** How to hook up `ampero2-mcp` + TONE3000 so an AI assistant can build patches, upload NAM A2 captures, and clean unused slots.
  - **Practical Ampero II Guides:** FOH/FRFR gain-staging (`Line` vs `Instrument`), LUFS level-matching explained, and safe SysEx tips.

---

### 4. Spotify Taste Integration & Band Setlist Tone Builder
*Goal: Pull your real listening habits and band setlist from Spotify to drive smarter tone creation and patch upgrades.*

- **Option A (Fastest — Public Playlist):** Parse a public Spotify playlist (band setlist / favorites) to extract artists, songs, and eras.
- **Option B (Full Account OAuth PKCE):** Lightweight Spotify API client (`developer.spotify.com` free Client ID) to read Top Artists, Top Tracks, and private playlists.
- **What we'll do with the data:**
  - Enrich `~/.gemini/config/skills/ampero2-tone-builder/SKILL.md` with your band's signature artists, tunings, and go-to amp/effect palettes.
  - Audit your existing presets against your band's setlist to spot gaps or upgrade older `.clo`/built-in patches with top-rated TONE3000 **NAM A2** captures.
  - Generate song-specific multi-scene patches (with 1 footswitch per scene, EXP1 Volume/Auto-Wah, and automatic `-25.2 LUFS` level-matching).

---

## Suggested Build Order
1. **Polish & publish `ampero2-mcp` to GitHub** *(establishes the repo, Releases, and CI foundation)*.
2. **Build & package `AmperoLeveler.exe`** *(immediate everyday utility for you + flagship download for the community page)*.
3. **Launch the GitHub Pages companion site** *(links directly to `AmperoLeveler.exe`, backup scripts, and `ampero2-mcp` docs)*.
4. **Connect Spotify & upgrade/build band patches** *(fun creative phase using all the tools we just shipped)*.
