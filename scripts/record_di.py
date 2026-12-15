"""Record a pure dry guitar reference DI from Ampero II USB In Ch 7 (WDM-KS 8-ch).

Usage:
    python scripts/record_di.py --duration 5
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import sounddevice as sd
from scipy.io import wavfile

SR = 44100
DEFAULT_OUT = Path.home() / ".ampero2_mcp" / "user_reference_di.wav"


def find_wdmks_ampero_in() -> int:
    for i, dev in enumerate(sd.query_devices()):
        host = sd.query_hostapis(dev["hostapi"])["name"]
        if "ampero" in dev["name"].lower() and "wdm-ks" in host.lower() and dev["max_input_channels"] >= 8:
            return i
    raise RuntimeError("WDM-KS 8-channel Ampero II audio input not found.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Record a dry guitar DI from Ampero II USB In Ch 7.")
    ap.add_argument("--duration", type=float, default=5.0, help="Recording length in seconds (default: 5.0)")
    ap.add_argument("--channel", type=int, default=7, help="1-based USB input channel carrying dry DI (default: 7)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Destination WAV path")
    args = ap.parse_args()

    in_idx = find_wdmks_ampero_in()
    print(f"Recording {args.duration:.1f}s from Ampero II WDM-KS (device={in_idx}, Ch {args.channel} @ {SR} Hz)...")
    rec = sd.rec(int(args.duration * SR), samplerate=SR, channels=8, device=in_idx, dtype="float32")
    sd.wait()

    di = rec[:, args.channel - 1]
    active = np.where(np.abs(di) > 10 ** (-50.0 / 20.0))[0]
    if len(active) < int(1.0 * SR):
        raise RuntimeError("Dry DI signal too quiet (< -50 dBFS). Check guitar volume and cable.")

    trimmed = di[active[0] : active[-1] + 1]
    peak_db = 20.0 * np.log10(max(float(np.max(np.abs(trimmed))), 1e-12))
    rms_db = 20.0 * np.log10(max(float(np.sqrt(np.mean(trimmed ** 2))), 1e-12))
    lufs = float(pyln.Meter(SR).integrated_loudness(trimmed))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(args.out), SR, trimmed.astype(np.float32))
    print(f"Saved {len(trimmed)/SR:.2f}s dry DI -> {args.out}")
    print(f"  Peak = {peak_db:.2f} dBFS | RMS = {rms_db:.2f} dBFS | Integrated = {lufs:.2f} LUFS")


if __name__ == "__main__":
    main()
