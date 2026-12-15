"""Calibrated zero-strum WDM-KS USB Re-Amp LUFS auto-leveler for Hotone Ampero II.

Uses your own dry guitar DI (~/.ampero2_mcp/user_reference_di.wav) at unity gain so
both linear clean amps and compressed high-gain amps respond identically to your real guitar.
Always mute your FRFR/monitors before running!

Usage:
    python scripts/reamp_leveler.py --ref A35-4 --slots A33-1 A35-3 A37-1
"""

from __future__ import annotations

import argparse
import struct
import time
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import sounddevice as sd
from scipy.io import wavfile

from ampero2_mcp.alg_db import AlgorithmDB
from ampero2_mcp.sysex import AmperoDevice, slot_label_to_index

SR = 44100
DEFAULT_DI = Path.home() / ".ampero2_mcp" / "user_reference_di.wav"
DEFAULT_BACKUP = Path.home() / "Documents" / "Ampero" / "Backup" / "_mcp_backups"


def find_wdmks_ampero() -> tuple[int, int]:
    in_idx = out_idx = None
    for i, dev in enumerate(sd.query_devices()):
        host = sd.query_hostapis(dev["hostapi"])["name"]
        if "ampero" in dev["name"].lower() and "wdm-ks" in host.lower():
            if dev["max_input_channels"] >= 8 and in_idx is None:
                in_idx = i
            if dev["max_output_channels"] >= 8 and out_idx is None:
                out_idx = i
    if in_idx is None or out_idx is None:
        raise RuntimeError(f"WDM-KS 8ch Ampero II audio devices not found (in={in_idx}, out={out_idx}).")
    return in_idx, out_idx


def load_di_buffer(di_path: Path, max_seconds: float = 3.5) -> np.ndarray:
    sr_in, raw = wavfile.read(str(di_path))
    if sr_in != SR:
        raise ValueError(f"Expected {SR} Hz WAV, got {sr_in} Hz: {di_path}")
    di = raw.astype(np.float32)
    if di.ndim > 1:
        di = di[:, 0]
    clip = di[: int(max_seconds * SR)]
    out8 = np.zeros((len(clip), 8), dtype=np.float32)
    out8[:, 2] = clip  # USB Out 3/4 -> Ampero Re-Amp input
    out8[:, 3] = clip
    return out8


def reamp_measure(dev: AmperoDevice, db: AlgorithmDB, p, sc: int, out8: np.ndarray, audio_dev: tuple[int, int], meter: pyln.Meter) -> tuple[float, float]:
    dev.set_scene(sc)
    time.sleep(0.08)
    orig_states = [p.get_slot_enabled(sc, s) for s in range(12)]
    meas_states = list(orig_states)
    # Bypass noise gates in RAM only (gate sidechain listens to physical jack)
    for s in range(12):
        if orig_states[s]:
            spec = db.get(p.get_slot_alg(s))
            if spec and spec.module == "DYN" and "gate" in spec.name.lower():
                meas_states[s] = False
    if meas_states != orig_states:
        dev.set_scene_states_live(sc, meas_states)
        time.sleep(0.08)

    rec = sd.playrec(out8, samplerate=SR, channels=8, device=audio_dev, dtype="float32")
    sd.wait()

    if meas_states != orig_states:
        dev.set_scene_states_live(sc, orig_states)
        time.sleep(0.05)

    wet = rec[int(0.2 * SR) :, :2]
    pk = 20.0 * np.log10(max(float(np.max(np.abs(wet))), 1e-12))
    lu = float(meter.integrated_loudness(wet))
    return lu, pk


def find_nam_slot(db: AlgorithmDB, p, sc: int) -> int | None:
    for s in range(12):
        if p.get_slot_enabled(sc, s):
            spec = db.get(p.get_slot_alg(s))
            if spec and spec.module == "NAM":
                return s
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="Zero-strum WDM-KS USB Re-Amp LUFS auto-leveler.")
    ap.add_argument("--ref", required=True, help="Reference preset slot to anchor LUFS (read-only, e.g. A35-4)")
    ap.add_argument("--ref-scene", type=int, default=0, help="0-based reference scene index (default: 0)")
    ap.add_argument("--slots", nargs="+", required=True, help="Preset slots to level-match (e.g. A33-1 A35-3)")
    ap.add_argument("--di", type=Path, default=DEFAULT_DI, help="Dry guitar DI WAV path (record with scripts/record_di.py)")
    ap.add_argument("--lead-boost", type=float, default=2.5, help="Lead/Solo boost in dB (default: 2.5)")
    ap.add_argument("--max-peak", type=float, default=-6.0, help="Hard peak ceiling in dBFS (default: -6.0)")
    ap.add_argument("--tolerance", type=float, default=0.65, help="Acceptable LUFS tolerance (default: 0.65)")
    ap.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP, help="Pre-write backup folder")
    args = ap.parse_args()

    audio_dev = find_wdmks_ampero()
    out8 = load_di_buffer(args.di)
    meter = pyln.Meter(SR)
    db = AlgorithmDB()

    with AmperoDevice() as dev:
        # 1. Measure reference patch read-only
        ref_idx = slot_label_to_index(args.ref)
        dev.select_preset(ref_idx)
        time.sleep(0.30)
        _, p_ref = dev.get_preset(ref_idx)
        orig_in_ref = struct.unpack_from("<h", p_ref._tags[6], 0)[0]
        dev.send(0x01050001, struct.pack("<hh", 0, 2), kind=0x12)
        time.sleep(0.15)
        try:
            ref_lufs, ref_pk = reamp_measure(dev, db, p_ref, args.ref_scene, out8, audio_dev, meter)
        finally:
            dev.send(0x01050001, struct.pack("<hh", 0, orig_in_ref), kind=0x12)
            time.sleep(0.12)

        print(f"Reference [{args.ref} '{p_ref.name}' S{args.ref_scene+1}]: {ref_lufs:.2f} LUFS (Peak {ref_pk:.1f} dBFS)")

        # 2. Level-match target presets
        for slot in args.slots:
            idx = slot_label_to_index(slot)
            dev.backup_slot_to_file(idx, args.backup_dir)
            dev.select_preset(idx)
            time.sleep(0.30)
            _, p = dev.get_preset(idx)
            orig_in = struct.unpack_from("<h", p._tags[6], 0)[0]
            modified = False

            dev.send(0x01050001, struct.pack("<hh", 0, 2), kind=0x12)
            time.sleep(0.15)
            try:
                for sc in range(p.n_scenes):
                    sc_name = p.get_scene_name(sc)
                    is_lead = any(k in sc_name.lower() for k in ("solo", "lead", "ld"))
                    target = ref_lufs + (args.lead_boost if is_lead else 0.0)
                    lu_before, pk_before = reamp_measure(dev, db, p, sc, out8, audio_dev, meter)
                    if not np.isfinite(lu_before) or lu_before < -65.0:
                        continue

                    nam_s = find_nam_slot(db, p, sc)
                    lu_cur, pk_cur = lu_before, pk_before
                    acts = []
                    for _ in range(3):
                        delta = target - lu_cur
                        if abs(delta) <= args.tolerance or nam_s is None:
                            break
                        if delta > 0:
                            headroom = args.max_peak - pk_cur
                            if headroom <= 0.4:
                                break
                            delta = min(delta, headroom)
                        cur_out = p.get_slot_params(sc, nam_s)[1]
                        new_out = max(-20.0, min(20.0, round((cur_out + delta) * 2.0) / 2.0))
                        if abs(new_out - cur_out) < 0.5:
                            break
                        dev.set_scene(sc)
                        dev.set_block_param_live(nam_s, 1, new_out)
                        p.set_param_value(sc, nam_s, 1, new_out)
                        acts.append(f"NAM Out {cur_out:+.1f}->{new_out:+.1f} dB")
                        modified = True
                        lu_cur, pk_cur = reamp_measure(dev, db, p, sc, out8, audio_dev, meter)

                    status = "OK" if not acts else ", ".join(acts)
                    print(f"  [{slot}] {p.name:16s} S{sc+1} [{sc_name:7s}] | {lu_before:6.2f} -> {lu_cur:6.2f} LUFS (tgt {target:6.2f}, Peak {pk_cur:5.1f}, {status})")
            finally:
                dev.send(0x01050001, struct.pack("<hh", 0, orig_in), kind=0x12)
                time.sleep(0.12)

            if modified:
                dev.set_scene(0)
                dev.save_preset_live(idx, p.name)
                print(f"  -> Saved {slot} '{p.name}'")


if __name__ == "__main__":
    main()
