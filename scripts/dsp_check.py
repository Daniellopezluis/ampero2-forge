"""Live per-slot DSP headroom verifier (0x010a0003) for Hotone Ampero II.

Checks every occupied slot across all scenes of one or more presets and reports
any slot with 0.0 remaining headroom (DSP overload risk).

Usage:
    python scripts/dsp_check.py --slots A35-3 A35-4 A33-4
"""

from __future__ import annotations

import argparse
import struct
import time

from ampero2_mcp.alg_db import AlgorithmDB
from ampero2_mcp.sysex import AmperoDevice, slot_label_to_index

CMD_DSP_TELEMETRY = 0x010A0003


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify live per-slot DSP headroom on Ampero II.")
    ap.add_argument("--slots", nargs="+", required=True, help="Preset slots to check (e.g. A35-3 A33-4)")
    args = ap.parse_args()

    db = AlgorithmDB()
    with AmperoDevice() as dev:
        for label in args.slots:
            idx = slot_label_to_index(label)
            dev.select_preset(idx)
            time.sleep(0.30)
            _, p = dev.get_preset(idx)
            active = [s for s in range(12) if p.get_slot_alg(s) != 0xFFFFFFFF]
            print(f"\n=== {label}: {p.name} (active slots: {active}) ===")
            for sc in range(p.n_scenes):
                dev.set_scene(sc)
                time.sleep(0.15)
                vals = {}
                for s in active:
                    resp = dev.request(
                        CMD_DSP_TELEMETRY,
                        struct.pack("<I", s),
                        expect_cmd=CMD_DSP_TELEMETRY,
                        kind=0x11,
                        timeout=2.5,
                    )
                    vals[s] = round(struct.unpack_from("<If", resp, 0)[1], 1) if len(resp) >= 8 else 0.0
                ok = all(v > 0.0 for v in vals.values())
                names = {s: (db.get(p.get_slot_alg(s)).name if db.get(p.get_slot_alg(s)) else f"Slot{s}") for s in active}
                status = "OK" if ok else "OVERLOAD!"
                print(f"  S{sc+1} [{p.get_scene_name(sc):7s}] {status:9s} | min={min(vals.values()):5.1f} | {vals}")
                if not ok:
                    bad = [f"{s}:{names[s]}" for s, v in vals.items() if v <= 0.0]
                    print(f"    -> Unallocated slots: {', '.join(bad)}")


if __name__ == "__main__":
    main()
