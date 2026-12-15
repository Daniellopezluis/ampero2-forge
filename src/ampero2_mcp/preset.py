"""Hotone Ampero II preset (.prst / raw TLV) decoder, editor, and encoder.

Supports Ampero II Stomp (3 scenes), Ampero II (4 scenes), and Ampero II Stage
(5 scenes) by reading schema dimensions dynamically from TLV Tag 0.
Preserves all unmodified tags and padding bytes for lossless round-trip editing.
"""

from __future__ import annotations

import base64
import json
import struct
from pathlib import Path
from typing import Any

from . import lzo1x
from .alg_db import AlgorithmDB

EMPTY_ALG = 0xFFFFFFFF
EMPTY_MOD = 0xFF
N_PARAMS = 25


def _decode_cstr(data: bytes) -> str:
    return data.split(b"\x00", 1)[0].split(b"\xff", 1)[0].decode("utf-8", errors="replace").strip()


def _encode_cstr(text: str, length: int, pad: int = 0x00) -> bytes:
    raw = text.encode("utf-8", errors="replace")[: length - 1]
    return raw + bytes([0x00]) + bytes([pad] * max(0, length - len(raw) - 1))


def parse_tlv(raw: bytes) -> dict[int, bytes]:
    tags: dict[int, bytes] = {}
    pos = 0
    total = len(raw)
    while pos + 8 <= total:
        tag, length = struct.unpack_from("<II", raw, pos)
        pos += 8
        tags[tag] = raw[pos : pos + length]
        pos += length
    return tags


def build_tlv(tags: dict[int, bytes]) -> bytes:
    out = bytearray()
    for tag in sorted(tags.keys()):
        payload = tags[tag]
        out += struct.pack("<II", tag, len(payload))
        out += payload
    return bytes(out)


class Preset:
    """Editable representation of an Ampero II preset (TLV tags 0..9)."""

    def __init__(self, raw_tlv: bytes):
        self._tags: dict[int, bytearray] = {k: bytearray(v) for k, v in parse_tlv(raw_tlv).items()}
        if 0 not in self._tags or 1 not in self._tags or 4 not in self._tags or 5 not in self._tags:
            raise ValueError("Invalid Ampero II TLV preset: missing required tags (0, 1, 4, 5)")

        t0 = self._tags[0]
        self.n_scenes: int = int(t0[0])
        self.n_slots: int = int(t0[2])
        if not (1 <= self.n_scenes <= 8) or self.n_slots != 12:
            raise ValueError(f"Unexpected preset dimensions: scenes={self.n_scenes}, slots={self.n_slots}")

        # Verify Tag 5 layout offsets
        self._t5_params_bytes = self.n_scenes * self.n_slots * N_PARAMS * 4
        self._t5_enabled_off = self._t5_params_bytes
        self._t5_vol_off = self._t5_enabled_off + self.n_scenes * self.n_slots
        self._t5_tempo_off = self._t5_vol_off + self.n_scenes * 2
        self._t5_names_off = len(self._tags[5]) - self.n_scenes * 8

    @classmethod
    def from_tlv(cls, raw_tlv: bytes) -> "Preset":
        return cls(raw_tlv)

    @classmethod
    def from_prst(cls, path: str | Path) -> "Preset":
        b64 = Path(path).read_text(encoding="ascii").strip()
        arr_json = base64.b64decode(b64).decode("ascii")
        compressed = bytes(json.loads(arr_json))
        raw = lzo1x.decompress(compressed)
        return cls(raw)

    def to_tlv(self) -> bytes:
        return build_tlv({k: bytes(v) for k, v in self._tags.items()})

    def to_prst_text(self) -> str:
        compressed = lzo1x.compress(self.to_tlv())
        arr_json = json.dumps(list(compressed), separators=(",", ":")).encode("ascii")
        return base64.b64encode(arr_json).decode("ascii")

    def to_prst(self, path: str | Path) -> None:
        Path(path).write_text(self.to_prst_text(), encoding="ascii")

    # ---- Tag 1: Info (version u32, name[17], author[20], info[50], style[10]) ----

    @property
    def version(self) -> int:
        return struct.unpack_from("<I", self._tags[1], 0)[0]

    @version.setter
    def version(self, val: int) -> None:
        struct.pack_into("<I", self._tags[1], 0, int(val))

    @property
    def name(self) -> str:
        return _decode_cstr(bytes(self._tags[1][4:21]))

    @name.setter
    def name(self, val: str) -> None:
        self._tags[1][4:21] = _encode_cstr(val, 17, pad=0x00)

    @property
    def author(self) -> str:
        return _decode_cstr(bytes(self._tags[1][21:41]))

    @author.setter
    def author(self, val: str) -> None:
        self._tags[1][21:41] = _encode_cstr(val, 20, pad=0x00)

    @property
    def info(self) -> str:
        return _decode_cstr(bytes(self._tags[1][41:91]))

    @info.setter
    def info(self, val: str) -> None:
        self._tags[1][41:91] = _encode_cstr(val, 50, pad=0x00)

    @property
    def style(self) -> str:
        return _decode_cstr(bytes(self._tags[1][91:101]))

    @style.setter
    def style(self, val: str) -> None:
        self._tags[1][91:101] = _encode_cstr(val, 10, pad=0x00)

    # ---- Tag 4: Slots (seq[12], mod[12], alg[12] u32) ----

    @property
    def slot_order(self) -> list[int]:
        return list(self._tags[4][0:12])

    @slot_order.setter
    def slot_order(self, order: list[int]) -> None:
        if len(order) != 12 or sorted(order) != list(range(12)):
            raise ValueError("slot_order must be a permutation of 0..11")
        self._tags[4][0:12] = bytes(order)

    def get_slot_module(self, slot: int) -> int:
        return int(self._tags[4][12 + slot])

    def get_slot_alg(self, slot: int) -> int:
        return struct.unpack_from("<I", self._tags[4], 24 + slot * 4)[0]

    def set_slot_alg(self, slot: int, module_index: int, alg_code: int) -> None:
        if not (0 <= slot < 12):
            raise ValueError(f"Invalid slot {slot} (must be 0..11)")
        self._tags[4][12 + slot] = module_index & 0xFF
        struct.pack_into("<I", self._tags[4], 24 + slot * 4, alg_code & 0xFFFFFFFF)

    # ---- Tag 5: Scenes ----

    def _check_scene(self, scene: int) -> None:
        if not (0 <= scene < self.n_scenes):
            raise ValueError(f"Invalid scene {scene} (must be 0..{self.n_scenes - 1})")

    def get_scene_name(self, scene: int) -> str:
        self._check_scene(scene)
        off = self._t5_names_off + scene * 8
        return _decode_cstr(bytes(self._tags[5][off : off + 8]))

    def set_scene_name(self, scene: int, name: str) -> None:
        self._check_scene(scene)
        off = self._t5_names_off + scene * 8
        self._tags[5][off : off + 8] = _encode_cstr(name, 8, pad=0x00)

    def get_scene_volume(self, scene: int) -> int:
        self._check_scene(scene)
        return struct.unpack_from("<H", self._tags[5], self._t5_vol_off + scene * 2)[0]

    def set_scene_volume(self, scene: int, volume: int) -> None:
        self._check_scene(scene)
        struct.pack_into("<H", self._tags[5], self._t5_vol_off + scene * 2, max(0, min(100, int(volume))))

    def get_scene_tempo(self, scene: int) -> int:
        self._check_scene(scene)
        return struct.unpack_from("<H", self._tags[5], self._t5_tempo_off + scene * 2)[0]

    def set_scene_tempo(self, scene: int, bpm: int) -> None:
        self._check_scene(scene)
        struct.pack_into("<H", self._tags[5], self._t5_tempo_off + scene * 2, max(40, min(300, int(bpm))))

    def get_slot_enabled(self, scene: int, slot: int) -> bool:
        self._check_scene(scene)
        return bool(self._tags[5][self._t5_enabled_off + scene * 12 + slot])

    def set_slot_enabled(self, scene: int, slot: int, enabled: bool) -> None:
        self._check_scene(scene)
        self._tags[5][self._t5_enabled_off + scene * 12 + slot] = 1 if enabled else 0

    def get_slot_params(self, scene: int, slot: int) -> list[float]:
        self._check_scene(scene)
        off = (scene * 12 + slot) * N_PARAMS * 4
        return list(struct.unpack_from(f"<{N_PARAMS}f", self._tags[5], off))

    def set_slot_params(self, scene: int, slot: int, values: list[float]) -> None:
        self._check_scene(scene)
        if len(values) != N_PARAMS:
            raise ValueError(f"Expected {N_PARAMS} floats, got {len(values)}")
        off = (scene * 12 + slot) * N_PARAMS * 4
        struct.pack_into(f"<{N_PARAMS}f", self._tags[5], off, *[float(v) for v in values])

    def set_param_value(self, scene: int, slot: int, param_id: int, value: float) -> None:
        self._check_scene(scene)
        if not (0 <= param_id < N_PARAMS):
            raise ValueError(f"Invalid param_id {param_id}")
        off = ((scene * 12 + slot) * N_PARAMS + param_id) * 4
        struct.pack_into("<f", self._tags[5], off, float(value))

    # ---- High-level editing helpers ----

    def set_block(
        self,
        slot: int,
        alg_code: int,
        alg_db: AlgorithmDB | None = None,
        module_index: int | None = None,
        enabled: bool = True,
        params: dict[str | int, float] | None = None,
        scenes: list[int] | None = None,
    ) -> dict[str, Any]:
        spec = alg_db.get(alg_code) if alg_db else None
        if module_index is None:
            if spec is None:
                raise ValueError(f"Algorithm 0x{alg_code:08x} not found in alg_db and module_index not provided")
            module_index = spec.category_index

        self.set_slot_alg(slot, module_index, alg_code)
        defaults = spec.default_param_array(N_PARAMS) if spec else [0.0] * N_PARAMS

        target_scenes = scenes if scenes is not None else list(range(self.n_scenes))
        for s in range(self.n_scenes):
            self.set_slot_params(s, slot, defaults)
            self.set_slot_enabled(s, slot, enabled if s in target_scenes else False)

        applied_params: dict[str, float] = {}
        if params:
            for key, val in params.items():
                pid, pname = self._resolve_param(spec, key)
                fval = float(val)
                for s in target_scenes:
                    self.set_param_value(s, slot, pid, fval)
                applied_params[pname] = fval

        return {
            "slot": slot,
            "alg_code": f"0x{alg_code:08x}",
            "name": spec.name if spec else f"0x{alg_code:08x}",
            "module": spec.module if spec else str(module_index),
            "enabled_scenes": target_scenes if enabled else [],
            "applied_params": applied_params,
        }

    def clear_block(self, slot: int) -> None:
        self.set_slot_alg(slot, EMPTY_MOD, EMPTY_ALG)
        zeros = [0.0] * N_PARAMS
        for s in range(self.n_scenes):
            self.set_slot_params(s, slot, zeros)
            self.set_slot_enabled(s, slot, False)

    def set_param_by_name(
        self,
        slot: int,
        param: str | int,
        value: float,
        alg_db: AlgorithmDB | None = None,
        scenes: list[int] | None = None,
    ) -> dict[str, Any]:
        alg_code = self.get_slot_alg(slot)
        if alg_code == EMPTY_ALG:
            raise ValueError(f"Slot {slot} is empty")
        spec = alg_db.get(alg_code) if alg_db else None
        pid, pname = self._resolve_param(spec, param)
        target_scenes = scenes if scenes is not None else list(range(self.n_scenes))
        for s in target_scenes:
            self.set_param_value(s, slot, pid, float(value))
        return {
            "slot": slot,
            "alg_name": spec.name if spec else f"0x{alg_code:08x}",
            "param_id": pid,
            "param_name": pname,
            "value": float(value),
            "scenes": target_scenes,
        }

    @staticmethod
    def _resolve_param(spec: Any, key: str | int) -> tuple[int, str]:
        if isinstance(key, int):
            p = spec.param_by_id(key) if spec else None
            return key, (p.name if p else f"Param {key}")
        if str(key).isdigit():
            pid = int(key)
            p = spec.param_by_id(pid) if spec else None
            return pid, (p.name if p else f"Param {pid}")
        if spec is None:
            raise ValueError(f"Cannot resolve parameter name '{key}' without AlgorithmDB")
        p = spec.param_by_name(str(key))
        if p is None:
            valid = [x.name for x in spec.params]
            raise ValueError(f"Parameter '{key}' not found on {spec.name}. Valid: {valid}")
        return p.id, p.name

    # ---- Readable summary ----

    def to_summary(self, alg_db: AlgorithmDB | None = None, scene: int | None = None) -> dict[str, Any]:
        order = self.slot_order
        scene_indices = [scene] if scene is not None else list(range(self.n_scenes))

        blocks_overview = []
        for chain_pos, slot in enumerate(order):
            alg_code = self.get_slot_alg(slot)
            if alg_code == EMPTY_ALG:
                continue
            spec = alg_db.get(alg_code) if alg_db else None
            blocks_overview.append(
                {
                    "chain_pos": chain_pos,
                    "slot": slot,
                    "module": spec.module if spec else str(self.get_slot_module(slot)),
                    "alg_code": f"0x{alg_code:08x}",
                    "name": spec.name if spec else f"0x{alg_code:08x}",
                }
            )

        scenes_out = []
        for s in scene_indices:
            self._check_scene(s)
            active_blocks = []
            for chain_pos, slot in enumerate(order):
                alg_code = self.get_slot_alg(slot)
                if alg_code == EMPTY_ALG:
                    continue
                spec = alg_db.get(alg_code) if alg_db else None
                raw_params = self.get_slot_params(s, slot)
                named_params: dict[str, float] = {}
                if spec and spec.params:
                    for ps in spec.params:
                        if 0 <= ps.id < N_PARAMS:
                            named_params[ps.name] = round(raw_params[ps.id], 3)
                else:
                    for idx, val in enumerate(raw_params[:8]):
                        named_params[f"p{idx}"] = round(val, 3)

                active_blocks.append(
                    {
                        "chain_pos": chain_pos,
                        "slot": slot,
                        "module": spec.module if spec else str(self.get_slot_module(slot)),
                        "alg_code": f"0x{alg_code:08x}",
                        "name": spec.name if spec else f"0x{alg_code:08x}",
                        "enabled": self.get_slot_enabled(s, slot),
                        "params": named_params,
                    }
                )
            scenes_out.append(
                {
                    "scene": s,
                    "name": self.get_scene_name(s),
                    "volume": self.get_scene_volume(s),
                    "tempo": self.get_scene_tempo(s),
                    "blocks": active_blocks,
                }
            )

        return {
            "name": self.name,
            "author": self.author,
            "style": self.style,
            "n_scenes": self.n_scenes,
            "slot_order": order,
            "blocks": blocks_overview,
            "scenes": scenes_out,
        }
