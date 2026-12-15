"""FastMCP server for Hotone Ampero II preset editing, NAM upload, and TONE3000 integration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as _MCPServer

from . import nam2namb
from .alg_db import AlgorithmDB
from .loudness import DEFAULT_TARGET_LUFS, analyze_nam_file, scan_nam_directory
from .preset import Preset
from .sysex import AmperoDevice, index_to_slot_label, slot_label_to_index
from .tone3000 import Tone3000Client

mcp = _MCPServer("ampero2-mcp")

_alg_db: AlgorithmDB | None = None
_t3k: Tone3000Client | None = None

DEFAULT_BACKUP_DIR = Path(os.environ.get("AMPERO_AUTO_BACKUP_DIR", Path.home() / "Documents" / "Ampero" / "Backup" / "_mcp_backups"))
DEFAULT_NAM_DIR = Path(os.environ.get("AMPERO_NAM_DIR", Path.home() / "Documents" / "Ampero" / "NAM" / "Tone3000"))


def get_alg_db() -> AlgorithmDB:
    global _alg_db
    if _alg_db is None:
        _alg_db = AlgorithmDB()
    return _alg_db


def get_t3k() -> Tone3000Client:
    global _t3k
    if _t3k is None:
        _t3k = Tone3000Client()
    return _t3k


def _parse_alg_code(raw: str | int) -> int:
    if isinstance(raw, int):
        return raw
    s = str(raw).strip()
    return int(s, 16) if s.lower().startswith("0x") else int(s)


# =============================================================================
# Device Inspection & Algorithm Catalog Tools
# =============================================================================


@mcp.tool()
def ampero_status() -> dict[str, Any]:
    """Check Ampero II USB connection, firmware version, current preset, and algorithm DB status."""
    db = get_alg_db()
    with AmperoDevice() as dev:
        fw = dev.get_firmware_version()
        cur_idx = dev.get_current_preset_index()
        irs = dev.get_user_ir_names()
        nams = dev.get_nam_names()
    return {
        "connected": True,
        "firmware": fw,
        "current_slot": index_to_slot_label(cur_idx),
        "current_index": cur_idx,
        "user_ir_count": len(irs),
        "nam_slot_count": len(nams),
        "alg_db_loaded": db.loaded,
        "alg_db_path": str(db.path) if db.path else None,
        "alg_count": len(db.by_code),
    }


@mcp.tool()
def ampero_search_algorithms(query: str = "", module: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """Search Ampero II amp, cab, drive, delay, reverb, mod, EQ, IR, CLONE, and NAM models.

    Args:
        query: Search term (e.g. 'JCM800', 'Tube Screamer', 'Big Muff', 'Tape Delay', 'Twin').
        module: Optional module filter (DYN, FREQ, WAH, DRV, AMP, PRE AMP, CAB, IR, EQ, MOD, DLY, RVB, VOL, CLONE, NAM).
        limit: Max results to return (default 20).
    """
    db = get_alg_db()
    if not db.loaded:
        raise RuntimeError("Local Hotone Ampero II algorithm DB not found. Set AMPERO_ALG_DB env var.")
    matches = db.search(query=query, module=module or None, limit=limit)
    return [
        {
            "alg_code": f"0x{m.code:08x}",
            "module": m.module,
            "category_index": m.category_index,
            "name": m.name,
            "classify": m.classify,
            "description": m.short_desc,
            "params": [
                {"id": p.id, "name": p.name, "default": p.default, "min": p.min_val, "max": p.max_val}
                for p in m.params
            ],
        }
        for m in matches
    ]


@mcp.tool()
def ampero_list_presets(start_slot: str = "A33-1", end_slot: str = "A46-4", non_empty_only: bool = True) -> list[dict[str, Any]]:
    """List presets currently stored on the Ampero II pedalboard within a slot range."""
    start_idx = slot_label_to_index(start_slot)
    end_idx = slot_label_to_index(end_slot)
    with AmperoDevice() as dev:
        all_presets = dev.get_preset_list()
    out = []
    for p in all_presets:
        if start_idx <= p["index"] <= end_idx:
            if non_empty_only and (not p["name"] or p["name"].lower() == "empty"):
                continue
            out.append(p)
    return out


@mcp.tool()
def ampero_list_user_irs() -> list[dict[str, Any]]:
    """List all User IRs loaded on the Ampero II with their slot numbers and algorithm codes."""
    with AmperoDevice() as dev:
        return dev.get_user_ir_names()


@mcp.tool()
def ampero_list_nam_slots() -> list[dict[str, Any]]:
    """List all NAM captures loaded on the Ampero II with their slot numbers and algorithm codes."""
    with AmperoDevice() as dev:
        return dev.get_nam_names()


# =============================================================================
# Preset Reading, Editing & Creation Tools
# =============================================================================


@mcp.tool()
def ampero_read_preset(slot: str, scene: int | None = None) -> dict[str, Any]:
    """Read and decode a preset directly from the Ampero II pedalboard (e.g. slot='A40-1').

    Args:
        slot: Slot label like 'A40-1' or 'A45-1'.
        scene: Optional 0-based scene index (0..3). Omit to return all scenes.
    """
    db = get_alg_db()
    with AmperoDevice() as dev:
        idx, preset = dev.get_preset(slot)
    summary = preset.to_summary(alg_db=db, scene=scene)
    summary["slot"] = index_to_slot_label(idx)
    summary["index"] = idx
    return summary


@mcp.tool()
def ampero_inspect_prst_file(path: str, scene: int | None = None) -> dict[str, Any]:
    """Decode a local .prst file into readable JSON with real amp/effect and parameter names."""
    db = get_alg_db()
    preset = Preset.from_prst(path)
    return preset.to_summary(alg_db=db, scene=scene)


@mcp.tool()
def ampero_edit_preset(
    slot: str,
    name: str | None = None,
    set_blocks: list[dict[str, Any]] | None = None,
    set_params: list[dict[str, Any]] | None = None,
    clear_slots: list[int] | None = None,
    scene_names: dict[str, str] | None = None,
    tempo: int | None = None,
    volume: int | None = None,
    backup_first: bool = True,
) -> dict[str, Any]:
    """Read an existing preset from the Ampero II, modify it, and push it back to the pedalboard.

    Automatically saves a .prst backup of the previous slot contents before writing.

    Args:
        slot: Target slot label (e.g. 'A45-1').
        name: Optional new preset name (max 16 chars).
        set_blocks: List of blocks to assign, each:
            {"slot": 0..11, "alg_code": "0x07000001", "enabled": true, "params": {"Gain": 65}, "scenes": [0,1,2,3]}
        set_params: List of parameter tweaks on existing blocks, each:
            {"slot": 0..11, "param": "Gain", "value": 70.0, "scenes": [0]}
        clear_slots: List of block slot indices (0..11) to clear.
        scene_names: Optional dict mapping scene index ("0".."3") to new name (max 7 chars).
        tempo: Optional BPM (40..300) applied to all scenes.
        volume: Optional patch volume (0..100) applied to all scenes.
        backup_first: Save automatic pre-write backup to _mcp_backups (default True).
    """
    db = get_alg_db()
    with AmperoDevice() as dev:
        idx = slot_label_to_index(slot)
        backup_path = dev.backup_slot_to_file(idx, DEFAULT_BACKUP_DIR) if backup_first else None
        dev.select_preset(idx)
        import time
        time.sleep(0.15)
        _, preset = dev.get_preset(idx)

        target_name = name if name is not None else preset.name

        # Firmware asserts SceneNum == SCENE_1 for any block add/clear/reorder!
        dev.set_scene(0)

        if clear_slots:
            for s_idx in clear_slots:
                dev.clear_block_live(int(s_idx))

        # Pass 1 (Scene 0 only): assign all block algorithms first
        resolved_blocks: list[tuple[int, Any, dict[str, Any]]] = []
        if set_blocks:
            for blk in set_blocks:
                b_slot = int(blk["slot"])
                alg_code = _parse_alg_code(blk["alg_code"])
                spec = db.get(alg_code)
                mod_idx = blk.get("module_index")
                if mod_idx is None:
                    if spec is None:
                        raise ValueError(f"Unknown alg_code 0x{alg_code:08x}; provide module_index")
                    mod_idx = spec.category_index
                dev.set_block_alg(b_slot, int(mod_idx), alg_code, enabled=bool(blk.get("enabled", True)))
                resolved_blocks.append((b_slot, spec, blk))

        # Pass 2: set per-scene parameters after all blocks are placed
        for b_slot, spec, blk in resolved_blocks:
            if blk.get("params"):
                target_scenes = blk.get("scenes") or [0]
                for sc in target_scenes:
                    dev.set_scene(int(sc))
                    for p_key, p_val in blk["params"].items():
                        pid, _ = Preset._resolve_param(spec, p_key)
                        dev.set_block_param_live(b_slot, pid, float(p_val))

        if set_params:
            _, refreshed = dev.get_preset(idx)
            for p in set_params:
                b_slot = int(p["slot"])
                alg_code = refreshed.get_slot_alg(b_slot)
                spec = db.get(alg_code)
                pid, _ = Preset._resolve_param(spec, p["param"])
                target_scenes = p.get("scenes") or [0]
                for sc in target_scenes:
                    dev.set_scene(int(sc))
                    dev.set_block_param_live(b_slot, pid, float(p["value"]))

        if scene_names:
            for s_key, s_name in scene_names.items():
                dev.set_scene_name_live(int(s_key), s_name)

        if tempo is not None:
            for s in range(preset.n_scenes):
                dev.set_scene_tempo_live(s, tempo)

        if volume is not None:
            for s in range(preset.n_scenes):
                dev.set_scene_volume_live(s, volume)

        dev.set_scene(0)
        dev.save_preset_live(idx, target_name)
        _, verified = dev.get_preset(idx)
        return {
            "slot": index_to_slot_label(idx),
            "index": idx,
            "name": verified.name,
            "ack_ok": True,
            "backup_saved": backup_path,
            "summary": verified.to_summary(alg_db=db, scene=0),
        }


@mcp.tool()
def ampero_create_preset(
    target_slot: str,
    name: str,
    blocks: list[dict[str, Any]],
    style: str = "",
    tempo: int = 120,
    volume: int = 80,
    backup_first: bool = True,
) -> dict[str, Any]:
    """Create a brand-new preset from scratch on the Ampero II (clearing all 12 blocks first).

    Args:
        target_slot: Destination slot label (e.g. 'A45-1').
        name: Preset name (max 16 chars).
        blocks: Signal chain blocks, each:
            {"slot": 0..11, "alg_code": "0x...", "enabled": true, "params": {"Gain": 65}}
        style: Optional style tag (max 9 chars).
        tempo: BPM (40..300, default 120).
        volume: Patch volume (0..100, default 80).
        backup_first: Automatically back up target_slot before overwriting (default True).
    """
    db = get_alg_db()
    with AmperoDevice() as dev:
        idx = slot_label_to_index(target_slot)
        backup_path = dev.backup_slot_to_file(idx, DEFAULT_BACKUP_DIR) if backup_first else None
        dev.select_preset(idx)
        import time
        time.sleep(0.15)
        _, current = dev.get_preset(idx)

        # Firmware asserts SceneNum == SCENE_1 for any block add/clear/reorder!
        dev.set_scene(0)

        # Clear any occupied blocks while on Scene 0
        for s_idx in range(12):
            if current.get_slot_alg(s_idx) != 0xFFFFFFFF:
                dev.clear_block_live(s_idx)
        dev.set_chain_order_live(list(range(12)))

        # If any block uses Chain B (slots 6..11), connect Chain A -> Chain B in serial
        if any(int(b["slot"]) >= 6 for b in blocks):
            import struct
            dev.send(0x01050001, struct.pack("<hh", 1, 5), kind=0x12)
            time.sleep(0.15)

        # Pass 1 (Scene 0 only): place all blocks first
        resolved_blocks: list[tuple[int, Any, dict[str, Any]]] = []
        for blk in blocks:
            b_slot = int(blk["slot"])
            alg_code = _parse_alg_code(blk["alg_code"])
            spec = db.get(alg_code)
            mod_idx = blk.get("module_index")
            if mod_idx is None:
                if spec is None:
                    raise ValueError(f"Unknown alg_code 0x{alg_code:08x}; provide module_index")
                mod_idx = spec.category_index
            dev.set_block_alg(b_slot, int(mod_idx), alg_code, enabled=bool(blk.get("enabled", True)))
            resolved_blocks.append((b_slot, spec, blk))

        # Pass 2: set per-scene parameters after all blocks are placed
        for b_slot, spec, blk in resolved_blocks:
            if blk.get("params"):
                target_scenes = blk.get("scenes") or list(range(current.n_scenes))
                for sc in target_scenes:
                    dev.set_scene(int(sc))
                    for p_key, p_val in blk["params"].items():
                        pid, _ = Preset._resolve_param(spec, p_key)
                        dev.set_block_param_live(b_slot, pid, float(p_val))

        for s in range(current.n_scenes):
            dev.set_scene_name_live(s, f"Scene {s + 1}")
            dev.set_scene_tempo_live(s, tempo)
            dev.set_scene_volume_live(s, volume)

        dev.set_scene(0)
        dev.save_preset_live(idx, name)
        _, verified = dev.get_preset(idx)
        return {
            "slot": index_to_slot_label(idx),
            "index": idx,
            "name": verified.name,
            "ack_ok": True,
            "backup_saved": backup_path,
            "summary": verified.to_summary(alg_db=db, scene=0),
        }


# =============================================================================
# NAM Conversion & Upload Tools
# =============================================================================


@mcp.tool()
def ampero_measure_lufs(duration: float = 4.5) -> dict[str, Any]:
    """Record live USB audio from the Ampero II while you strum and return true LUFS + Peak dBFS."""
    from .leveler import measure_lufs
    return measure_lufs(duration=duration)


@mcp.tool()
def ampero_nam_loudness(path: str, target_lufs: float = DEFAULT_TARGET_LUFS) -> Any:
    """Analyze LUFS loudness of a .nam file or folder and compute recommended Ampero II NAM Output dB.

    Args:
        path: Path to a single .nam file or a directory containing .nam files.
        target_lufs: Target reference loudness in LUFS (default -18.5).
    """
    p = Path(path)
    if p.is_dir():
        return scan_nam_directory(p, target_lufs=target_lufs)
    if p.is_file():
        return analyze_nam_file(p, target_lufs=target_lufs)
    raise FileNotFoundError(f"Path not found: {path}")


@mcp.tool()
def ampero_upload_nam(
    nam_file_path: str,
    nam_slot: int,
    name: str = "",
    target_lufs: float = DEFAULT_TARGET_LUFS,
) -> dict[str, Any]:
    """Convert a local .nam file to .namb and upload it directly to a NAM slot (1..30) on the Ampero II.

    Also reads the .nam file's LUFS loudness metadata and returns recommended_output_db for level matching.

    Args:
        nam_file_path: Path to the local .nam file.
        nam_slot: Target NAM slot number (1..30).
        name: Display name on the pedal (max 16 chars; defaults to filename stem).
        target_lufs: Target reference loudness in LUFS (default -18.5).
    """
    src = Path(nam_file_path)
    if not src.is_file():
        raise FileNotFoundError(f"NAM file not found: {src}")
    display_name = (name or src.stem)[:16]
    import json
    loud_info = analyze_nam_file(src, target_lufs=target_lufs)
    namb_bytes = nam2namb.convert(json.loads(src.read_text(encoding="utf-8")))
    with AmperoDevice() as dev:
        res = dev.upload_nam(nam_slot=nam_slot, name=display_name, namb_bytes=namb_bytes)
    res["loudness_lufs"] = loud_info["loudness_lufs"]
    res["target_lufs"] = target_lufs
    res["recommended_output_db"] = loud_info["recommended_output_db"]
    return res


# =============================================================================
# TONE3000 Search & Download Tools
# =============================================================================


@mcp.tool()
def tone3000_login(publishable_key: str = "") -> dict[str, Any]:
    """Authenticate with TONE3000 via browser OAuth PKCE using your free publishable key (t3k_pub_...)."""
    return get_t3k().login_oauth_pkce(publishable_key=publishable_key or None)


@mcp.tool()
def tone3000_search(query: str, gear: str = "", page_size: int = 10) -> Any:
    """Search TONE3000 for NAM captures (requires prior tone3000_login)."""
    return get_t3k().search_tones(query=query, gear=gear or None, page_size=page_size)


@mcp.tool()
def tone3000_trending(gear: str = "") -> Any:
    """List top 10 trending tones on TONE3000 (optional gear filter like 'amp', 'amp-cab', 'pedal')."""
    return get_t3k().list_trending(gear=gear or None)


@mcp.tool()
def tone3000_download_nam(tone_id: int, model_index: int = 0, output_dir: str = "") -> dict[str, Any]:
    """Download a .nam capture from TONE3000 into your local NAM library folder."""
    dest = Path(output_dir) if output_dir else DEFAULT_NAM_DIR
    return get_t3k().download_model(tone_id=tone_id, output_dir=dest, model_index=model_index)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
