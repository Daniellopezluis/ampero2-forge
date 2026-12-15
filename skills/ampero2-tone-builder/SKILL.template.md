---
name: ampero2-tone-builder
description: >-
  Build, tweak, level-match, and manage presets and NAM A2 captures on a
  Hotone Ampero II (v1.4.0) pedalboard using the ampero2 MCP server and TONE3000.
---

# Ampero II Tone-Builder Playbook (Template)

> Copy this file to your local AI agent skills folder and fill in Section 1 & Section 5 with your own rig, guitars, and musical tastes.

## 1. Rig Profile (Customize This)
- **Pedalboard:** Hotone Ampero II (Firmware `V1.4.0`, 4 scenes, 4 footswitches, 12 effect slots `0..11`).
- **Monitoring / Live Output:** e.g., Direct to FOH (Line level) + FRFR monitor with Global EQ.
- **Primary Guitars:** e.g., Humbucker guitar / Single-coil guitar.
- **Safe Scratch / Test Slots:** `A45-1` onwards (keep `backup_first=True` so pre-write `.prst` backups are saved automatically).

## 2. Footswitch & Expression Pedal Conventions
- **Multi-Scene Patches:** Assign 1 footswitch per scene (`FS1..FS4 -> Scene 1..4`, codes `[27, 28, 29, 30]`). Set `Trail = 1.0` on Delay and Reverb blocks.
- **Single-Scene Patches:** Assign footswitches to triggerable stomp effects (Boost, Mod, Delay, Reverb).
- **Expression Pedal (`EXP 1`):**
  - If the patch has a **Wah** block: Assign EXP1 to Wah Position (`param_id=3`) with `auto_off=True, off_time_ms=600`.
  - If the patch has **NO Wah**: Assign EXP1 to **Patch Volume** (`slot=0x0C, min=0, max=<preset's actual Scene Volume>` — NEVER hardcode `max=100` or toe-down breaks level-matching!).

## 3. Loudness Level-Matching (Real-Guitar Dry DI Re-Amp)
- Record a 5-second dry reference DI off Ampero II **USB In Ch 7** (`python scripts/record_di.py`) and save to `~/.ampero2_mcp/user_reference_di.wav`.
- **NEVER** normalize a re-amp test DI to `-4 dBFS`! Overdriving linear clean amps during re-amp tricks the leveler into slashing clean `NAM Output` by 10–15 dB while leaving compressed high-gain amps unchanged.
- Use `python scripts/reamp_leveler.py --ref <REF_SLOT> --slots ...` with your real dry DI at unity gain:
  - Matches clean & rhythm scenes 1:1 (`0 dB` offset) against your live reference patch.
  - Adds `+2.5 dB` (configurable) for Lead/Solo scenes.
  - Enforces a strict **`Peak <= -6.0 dBFS`** safety ceiling so clean strums never clip.
  - Always mute monitors/FRFR before running WDM-KS USB Re-Amp sweeps!

## 4. Dual-Core Signal Chain & DSP Safety Rules (Verified on v1.4.0)
- **Never combine `Digital Octa` + `NAM` + `Reverb/Delay`**, or a built-in `AMP`/`CAB` + `NAM` in the same preset.
- Watch out for DSP-heavy blocks alongside a NAM (`Faun Drive` Klon, `Tube Spring`, `2290 Mod`, or stacking 2 dirt pedals + Stereo Delay + Plate Reverb).
- **Always verify live per-slot DSP headroom (`0x010a0003`) after reloading from flash** (`python scripts/dsp_check.py --slots ...`). Every active slot must report **`> 0.0`** (aim for `>= 40` headroom so presets never lock up or crackle on load).
- **Empty preset routing:** Empty slots default to Chain B disconnected. Always send `0x01050001` (`struct.pack("<hh", 1, 5)`) to wire Chain A -> Chain B in serial whenever using slots `6..11`.

## 5. Musical Tastes & Reference Rigs (Customize This)
- Add your favorite bands, tunings, and signature amp/effect combinations here.

## 6. Hardware Safety Rules (Ampero II v1.4.0)
- **Windows USB-MIDI is single-client:** Close the official Ampero II Editor before live SysEx operations.
- **Firmware Assertion Rule (`SceneNum == SCENE_1`):** Always switch to **Scene 0 (Scene 1)** before adding, swapping, clearing, or reordering blocks (`0x01040002`, `0x01040001`). Only switch scenes afterward for per-scene params/states.
- **Check free NAM slots first** (`ampero_list_nam_slots`) before uploading a new capture.
- **Always search for `architecture=2` (NAM A2)** when downloading from TONE3000.
