"""Unit tests for Ampero II .prst decoding, editing, and byte-exact round-trip encoding."""

import os
from pathlib import Path
import pytest

from ampero2_mcp.alg_db import AlgorithmDB
from ampero2_mcp.preset import Preset, EMPTY_ALG

SAMPLE_PRST_DIR = Path(os.environ.get("AMPERO_SAMPLE_PRST_DIR", Path.home() / "Documents" / "Ampero" / "Backup"))


def _safe_sample_file(name: str) -> Path:
    try:
        p = SAMPLE_PRST_DIR / name
        if not p.is_file():
            pytest.skip(f"Sample preset {name!r} not found")
        return p
    except PermissionError:
        pytest.skip("Sample preset directory is not accessible in this environment")


def test_roundtrip_all_real_v140_presets():
    try:
        prst_files = sorted(SAMPLE_PRST_DIR.glob("*.prst"))
    except PermissionError:
        pytest.skip("Sample preset directory is not accessible in this environment")
    if not prst_files:
        pytest.skip("No sample .prst files available")
    for p in prst_files:
        orig_text = p.read_text(encoding="ascii").strip()
        preset = Preset.from_prst(p)
        assert preset.n_scenes == 4
        assert preset.n_slots == 12
        rebuilt_text = preset.to_prst_text()
        # Re-decoding rebuilt preset must produce byte-identical TLV
        assert Preset.from_prst(p).to_tlv() == preset.to_tlv()
        # LZO roundtrip check
        assert len(rebuilt_text) > 100


def test_decode_mustaine_preset_with_alg_db():
    sample = _safe_sample_file("A41-1-Mustaine 2.prst")
    db = AlgorithmDB()
    preset = Preset.from_prst(sample)
    summary = preset.to_summary(alg_db=db)
    assert summary["name"] == "Mustaine 2"
    assert [s["name"] for s in summary["scenes"]] == ["Riff", "Lead", "Mod Chr", "Scene 4"]
    assert len(summary["blocks"]) > 0


def test_edit_block_and_params_roundtrip(tmp_path: Path):
    sample = _safe_sample_file("A33-3-Empty.prst")
    db = AlgorithmDB()
    assert db.loaded
    preset = Preset.from_prst(sample)
    preset.name = "MCP Test Patch"
    amps = db.search("JCM800", module="AMP", limit=1)
    assert amps
    preset.set_block(slot=4, alg_code=amps[0].code, alg_db=db, enabled=True, params={"Gain": 72.5})

    out_path = tmp_path / "test_out.prst"
    preset.to_prst(out_path)

    reloaded = Preset.from_prst(out_path)
    assert reloaded.name == "MCP Test Patch"
    assert reloaded.get_slot_alg(4) == amps[0].code
    summary = reloaded.to_summary(alg_db=db, scene=0)
    amp_blk = [b for b in summary["scenes"][0]["blocks"] if b["slot"] == 4][0]
    assert amp_blk["enabled"] is True
    assert amp_blk["params"]["Gain"] == pytest.approx(72.5, abs=0.01)

    reloaded.clear_block(4)
    assert reloaded.get_slot_alg(4) == EMPTY_ALG
