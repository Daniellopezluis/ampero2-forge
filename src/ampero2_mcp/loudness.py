"""NAM loudness (LUFS) analysis and Ampero II output-level compensation."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# Calibrated to typical full-rig NAM captures (~ -18.5 LUFS)
DEFAULT_TARGET_LUFS = float(os.environ.get("AMPERO_TARGET_LUFS", "-18.5"))


def compute_output_db(loudness_lufs: float, target_lufs: float = DEFAULT_TARGET_LUFS) -> float:
    """Compute recommended Ampero II NAM block Output dB (-20.0 .. +20.0)."""
    delta = target_lufs - float(loudness_lufs)
    clamped = max(-20.0, min(20.0, delta))
    return round(clamped * 2.0) / 2.0  # 0.5 dB steps


def analyze_nam_file(path: str | Path, target_lufs: float = DEFAULT_TARGET_LUFS) -> dict[str, Any]:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    meta = data.get("metadata") or {}
    loudness = meta.get("loudness")
    rec_db = compute_output_db(float(loudness), target_lufs) if loudness is not None else None
    return {
        "file": p.name,
        "path": str(p),
        "architecture": data.get("architecture"),
        "version": data.get("version"),
        "sample_rate": data.get("sample_rate"),
        "loudness_lufs": round(float(loudness), 2) if loudness is not None else None,
        "target_lufs": target_lufs,
        "recommended_output_db": rec_db,
    }


def scan_nam_directory(directory: str | Path, target_lufs: float = DEFAULT_TARGET_LUFS) -> list[dict[str, Any]]:
    root = Path(directory)
    results: list[dict[str, Any]] = []
    for f in sorted(root.rglob("*.nam")):
        try:
            results.append(analyze_nam_file(f, target_lufs=target_lufs))
        except Exception as exc:
            results.append({"file": f.name, "path": str(f), "error": str(exc)})
    results.sort(key=lambda r: (r.get("loudness_lufs") is None, r.get("loudness_lufs") or 0.0))
    return results
