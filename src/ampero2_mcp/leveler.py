"""Real-time USB Audio LUFS meter & interactive auto-leveler for Hotone Ampero II.

Measures ITU-R BS.1770-4 integrated LUFS directly from the Ampero II USB audio
interface while you strum, then adjusts per-scene NAM Output (or Scene Volume)
over USB-MIDI SysEx to hit your target loudness cleanly.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyloudnorm as pyln
import sounddevice as sd

from .alg_db import AlgorithmDB
from .sysex import AmperoDevice, index_to_slot_label, slot_label_to_index

DEFAULT_TARGET_LUFS = -16.0
DEFAULT_BACKUP_DIR = Path.home() / "Documents" / "Ampero" / "Backup" / "_mcp_backups"


def find_ampero_audio_input() -> tuple[int, str, int]:
    """Find the Ampero II USB audio input device index, name, and default sample rate."""
    devices = sd.query_devices()
    candidates: list[tuple[int, dict[str, Any]]] = []
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) >= 1 and "ampero" in str(dev.get("name", "")).lower():
            candidates.append((idx, dev))
    if not candidates:
        available = [f"{i}: {d['name']} (in={d['max_input_channels']})" for i, d in enumerate(devices) if d["max_input_channels"] > 0]
        raise RuntimeError(
            "Ampero II USB audio input device not found. "
            f"Available input devices: {available}"
        )
    # Prefer WASAPI or MME stereo input (channels >= 2)
    candidates.sort(key=lambda x: (x[1]["max_input_channels"] >= 2, x[1]["default_samplerate"]), reverse=True)
    idx, dev = candidates[0]
    return idx, str(dev["name"]), int(dev["default_samplerate"])


def measure_lufs(duration: float = 5.0, device_index: int | None = None, sample_rate: int | None = None) -> dict[str, Any]:
    """Record audio from the Ampero II USB input and compute LUFS + Peak dBFS."""
    if device_index is None or sample_rate is None:
        device_index, dev_name, sample_rate = find_ampero_audio_input()
    else:
        dev_name = str(sd.query_devices(device_index)["name"])

    channels = min(2, int(sd.query_devices(device_index)["max_input_channels"]))
    n_samples = int(duration * sample_rate)
    audio = sd.rec(n_samples, samplerate=sample_rate, channels=channels, dtype="float32", device=device_index)
    sd.wait()

    # Trim leading/trailing near-silence (below -50 dBFS) so pause before strumming doesn't skew LUFS
    mono_abs = np.max(np.abs(audio), axis=1) if audio.ndim > 1 else np.abs(audio)
    active_idx = np.where(mono_abs > 10 ** (-50.0 / 20.0))[0]
    if len(active_idx) < int(0.5 * sample_rate):
        return {
            "device": dev_name,
            "sample_rate": sample_rate,
            "lufs": None,
            "peak_dbfs": -120.0,
            "error": "Signal too quiet (below -50 dBFS). Check guitar volume and Ampero USB Rec Level.",
        }

    trimmed = audio[active_idx[0] : active_idx[-1] + 1]
    peak = float(np.max(np.abs(trimmed)))
    peak_dbfs = round(20.0 * np.log10(max(peak, 1e-12)), 2)

    meter = pyln.Meter(sample_rate)
    lufs = float(meter.integrated_loudness(trimmed))
    return {
        "device": dev_name,
        "sample_rate": sample_rate,
        "active_seconds": round(len(trimmed) / sample_rate, 2),
        "lufs": round(lufs, 2),
        "peak_dbfs": peak_dbfs,
    }


def _find_nam_or_clone_slot(preset: Any, db: AlgorithmDB, scene: int) -> tuple[int, str] | None:
    for slot in range(12):
        if not preset.get_slot_enabled(scene, slot):
            continue
        alg = preset.get_slot_alg(slot)
        spec = db.get(alg)
        if spec and spec.module == "NAM":
            return slot, "NAM"
    return None


def interactive_level_match(
    slots: list[str],
    target_lufs: float = DEFAULT_TARGET_LUFS,
    solo_boost_db: float = 2.5,
    duration: float = 4.5,
    all_scenes: bool = False,
) -> None:
    """Interactively level-match one or more Ampero II presets using live USB audio."""
    dev_idx, dev_name, sr = find_ampero_audio_input()
    db = AlgorithmDB()
    print(f"USB Audio Input : {dev_name} ({sr} Hz)")
    print(f"Target Loudness : {target_lufs:.1f} LUFS (Solo scenes: {target_lufs + solo_boost_db:.1f} LUFS)")
    print("-" * 65)

    with AmperoDevice() as dev:
        for slot_str in slots:
            idx = slot_label_to_index(slot_str)
            label = index_to_slot_label(idx)
            dev.select_preset(idx)
            time.sleep(0.2)
            _, preset = dev.get_preset(idx)
            if not preset.name or preset.name.lower() == "empty":
                print(f"[{label}] Empty — skipping.")
                continue

            backup_file = dev.backup_slot_to_file(idx, DEFAULT_BACKUP_DIR)
            print(f"\n=== [{label}] {preset.name} (backup: {Path(backup_file).name}) ===")

            scene_indices = list(range(preset.n_scenes)) if all_scenes else [0]
            changed = False

            for sc in scene_indices:
                sc_name = preset.get_scene_name(sc)
                is_solo = any(k in sc_name.lower() for k in ("solo", "lead"))
                sc_target = target_lufs + (solo_boost_db if is_solo else 0.0)
                dev.set_scene(sc)
                time.sleep(0.1)

                nam_hit = _find_nam_or_clone_slot(preset, db, sc)

                while True:
                    ans = input(
                        f"  Scene {sc + 1} [{sc_name}] (target {sc_target:.1f} LUFS) — "
                        "Press Enter to record 4.5s strum (or 's' to skip): "
                    ).strip().lower()
                    if ans == "s":
                        break

                    print(f"    Strum steadily for {duration:.1f}s NOW...")
                    res = measure_lufs(duration=duration, device_index=dev_idx, sample_rate=sr)
                    if res.get("lufs") is None:
                        print(f"    ! {res.get('error')}")
                        continue

                    lufs = res["lufs"]
                    peak = res["peak_dbfs"]
                    delta = round(sc_target - lufs, 1)
                    print(f"    Measured: {lufs:.1f} LUFS | Peak: {peak:.1f} dBFS | Delta: {delta:+.1f} dB")

                    if abs(delta) <= 0.7:
                        print("    -> Right on target!")
                        break

                    if nam_hit is not None:
                        nam_slot, _ = nam_hit
                        cur_out = preset.get_slot_params(sc, nam_slot)[1]
                        new_out = max(-20.0, min(20.0, round((cur_out + delta) * 2.0) / 2.0))
                        print(f"    -> Adjusting NAM Slot {nam_slot} Output: {cur_out:+.1f} dB -> {new_out:+.1f} dB")
                        dev.set_block_param_live(nam_slot, 1, new_out)
                        preset.set_param_value(sc, nam_slot, 1, new_out)
                        changed = True
                    else:
                        cur_vol = preset.get_scene_volume(sc)
                        # Approximate ~0.2 dB per volume point near 50..100
                        vol_step = int(round(delta * 4.0))
                        new_vol = max(10, min(100, cur_vol + vol_step))
                        print(f"    -> Adjusting Scene {sc + 1} Volume: {cur_vol} -> {new_vol}")
                        dev.set_scene_volume_live(sc, new_vol)
                        preset.set_scene_volume(sc, new_vol)
                        changed = True

                    recheck = input("    Re-measure to verify? [Y/n]: ").strip().lower()
                    if recheck == "n":
                        break

            if changed:
                dev.set_scene(0)
                dev.save_preset_live(idx, preset.name)
                print(f"  Saved [{label}] {preset.name} to hardware!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Interactive USB Audio LUFS level-matcher for Hotone Ampero II")
    parser.add_argument("--slots", nargs="+", required=True, help="Preset slot(s), e.g. A45-2 A40-1")
    parser.add_argument("--target", type=float, default=DEFAULT_TARGET_LUFS, help="Target LUFS (default -16.0)")
    parser.add_argument("--solo-boost", type=float, default=2.5, help="Extra dB for Solo/Lead scenes (default +2.5)")
    parser.add_argument("--duration", type=float, default=4.5, help="Strum measurement seconds (default 4.5)")
    parser.add_argument("--all-scenes", action="store_true", help="Level-match all 4 scenes in each preset")
    args = parser.parse_args()
    interactive_level_match(
        slots=args.slots,
        target_lufs=args.target,
        solo_boost_db=args.solo_boost,
        duration=args.duration,
        all_scenes=args.all_scenes,
    )


if __name__ == "__main__":
    main()
