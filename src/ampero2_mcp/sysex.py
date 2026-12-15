"""Hotone Ampero II USB-MIDI SysEx transport and hardware client.

Protocol framing & command catalog derived from dtnprt/ampero2-com-re (MIT License).
"""

from __future__ import annotations

import re
import struct
import time
from pathlib import Path
from typing import Any

import mido

from . import lzo1x
from .preset import Preset

HEADER = bytes.fromhex("f021254d500000")
CHUNK_SIZE = 185

# SysEx Command Codes
CMD_CONNECT = 0x05000017
CMD_CURRENT_PRESET = 0x00090000
CMD_PRESET_DUMP = 0x01000000
CMD_PRESET_IMPORT = 0x01000001
CMD_PRESET_LIST = 0x01080000
CMD_CURRENT_SCENE = 0x03000001
CMD_FIRMWARE_VERSION = 0x03000005
CMD_STATUS_FLAG = 0x03000003
CMD_CHAIN_REORDER = 0x01040001
CMD_FS_GET = 0x01030000
CMD_FS_SET = 0x01030001
CMD_CHAIN_IO = 0x01050001
CMD_EXP_TARGET = 0x01060002
CMD_EXP_RANGE = 0x01060003
CMD_SET_BLOCK_ALG = 0x01040002
CMD_SET_BLOCK_PARAM = 0x01040003
CMD_SET_SCENE_VOL = 0x01090001
CMD_SET_SCENE_BPM = 0x01090002
CMD_SET_SCENE_STATES = 0x01090004
CMD_SET_SCENE_NAME = 0x01090007
CMD_DSP_TELEMETRY = 0x010A0003
CMD_USER_IR_UPLOAD = 0x04000000
CMD_USER_IR_NAMES = 0x04000003
CMD_SAVE_PRESET = 0x05000000
CMD_ACK = 0x06000000
CMD_NAM_UPLOAD = 0x08000000
CMD_NAM_DELETE = 0x08000001
CMD_NAM_NAMES = 0x08000003


def slot_label_to_index(label: str | int, slots_per_bank: int = 4) -> int:
    """Convert Ampero II slot label (e.g. 'A45-1', 'A33-2') or int to 0-based index."""
    if isinstance(label, int):
        return label
    s = str(label).strip().upper()
    if s.isdigit():
        return int(s)
    m = re.fullmatch(r"([A-Z])(\d+)-(\d+)", s)
    if not m:
        raise ValueError(f"Invalid slot label '{label}'. Expected format like 'A45-1' or an integer index.")
    bank_num = int(m.group(2))
    slot_num = int(m.group(3))
    if bank_num < 1 or not (1 <= slot_num <= slots_per_bank):
        raise ValueError(f"Slot '{label}' out of range (bank >= 1, slot 1..{slots_per_bank})")
    return (bank_num - 1) * slots_per_bank + (slot_num - 1)


def index_to_slot_label(index: int, slots_per_bank: int = 4) -> str:
    """Convert 0-based preset index to Ampero II slot label (e.g. 176 -> 'A45-1')."""
    bank = (index // slots_per_bank) + 1
    slot = (index % slots_per_bank) + 1
    return f"A{bank:02d}-{slot}"


def encode_sysex(cmd: int, payload: bytes = b"", kind: int = 0x12) -> list[bytes]:
    """Encode a command and payload into chunked Ampero II SysEx frames (F0..F7)."""
    lzo = lzo1x.compress(payload) if payload else b""
    stream = struct.pack("<II", cmd, len(lzo)) + lzo
    total = len(stream)
    frames: list[bytes] = []
    for off in range(0, max(total, 1), CHUNK_SIZE):
        chunk = stream[off : off + CHUNK_SIZE]
        nibbles = bytearray()
        for b in chunk:
            nibbles.append(b >> 4)
            nibbles.append(b & 0x0F)
        cs = sum(nibbles) & 0x7F
        frame = (
            HEADER
            + bytes(
                [
                    cs,
                    kind,
                    total & 0x7F,
                    (total >> 7) & 0x7F,
                    off & 0x7F,
                    (off >> 7) & 0x7F,
                ]
            )
            + bytes(nibbles)
            + b"\xf7"
        )
        frames.append(frame)
    return frames


def parse_frame(frame: bytes) -> dict[str, Any] | None:
    if not frame.startswith(HEADER) or len(frame) < 14 or frame[-1] != 0xF7:
        return None
    nib = frame[13:-1]
    data = bytes((nib[i] << 4) | nib[i + 1] for i in range(0, len(nib) - 1, 2))
    return {
        "cs": frame[7],
        "kind": frame[8],
        "total": frame[9] | (frame[10] << 7),
        "offset": frame[11] | (frame[12] << 7),
        "data": data,
    }


class FrameAssembler:
    """Reassembles multi-chunk SysEx responses from the Ampero II."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._total = 0
        self._kind = 0

    def feed(self, frame: bytes) -> dict[str, Any] | None:
        parsed = parse_frame(frame)
        if parsed is None:
            return None
        if parsed["offset"] == 0:
            self._buf = bytearray()
            self._total = parsed["total"]
            self._kind = parsed["kind"]
        if parsed["offset"] != len(self._buf):
            return None
        self._buf += parsed["data"]
        if len(self._buf) >= self._total:
            raw = bytes(self._buf)
            self._buf = bytearray()
            if len(raw) < 8:
                return None
            cmd, lzo_len = struct.unpack_from("<II", raw, 0)
            lzo_bytes = raw[8 : 8 + lzo_len]
            payload = lzo1x.decompress(lzo_bytes) if lzo_len else b""
            return {"cmd": cmd, "kind": self._kind, "payload": payload}
        return None


def find_ampero_ports() -> tuple[str, str]:
    in_ports = [n for n in mido.get_input_names() if "ampero" in n.lower()]
    out_ports = [n for n in mido.get_output_names() if "ampero" in n.lower()]
    if not in_ports or not out_ports:
        raise RuntimeError(
            f"Ampero II MIDI port not found. Available IN={mido.get_input_names()}, OUT={mido.get_output_names()}. "
            "Make sure the pedal is connected via USB and Ampero II Editor is closed."
        )
    return in_ports[0], out_ports[0]


class AmperoDevice:
    """Context-managed USB-MIDI SysEx client for Hotone Ampero II."""

    def __init__(self, in_port: str | None = None, out_port: str | None = None, slots_per_bank: int = 4):
        self._in_name = in_port
        self._out_name = out_port
        self.slots_per_bank = slots_per_bank
        self._inp: Any = None
        self._outp: Any = None
        self._assembler = FrameAssembler()

    def __enter__(self) -> "AmperoDevice":
        if not self._in_name or not self._out_name:
            self._in_name, self._out_name = find_ampero_ports()
        self._inp = mido.open_input(self._in_name)
        self._outp = mido.open_output(self._out_name)
        # Drain any stale pending messages
        for _ in self._inp.iter_pending():
            pass
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._inp:
            self._inp.close()
        if self._outp:
            self._outp.close()

    def send(self, cmd: int, payload: bytes = b"", kind: int = 0x12, frame_delay: float = 0.01) -> None:
        frames = encode_sysex(cmd, payload, kind=kind)
        for i, frame in enumerate(frames):
            self._outp.send(mido.Message("sysex", data=list(frame[1:-1])))
            if i + 1 < len(frames) and frame_delay > 0:
                time.sleep(frame_delay)

    def drain_input(self) -> None:
        for _ in self._inp.iter_pending():
            pass
        self._assembler = FrameAssembler()

    def request(
        self,
        cmd: int,
        payload: bytes = b"",
        expect_cmd: int | None = None,
        kind: int = 0x11,
        timeout: float = 3.0,
        frame_delay: float = 0.01,
    ) -> bytes:
        target = expect_cmd if expect_cmd is not None else cmd
        self.drain_input()
        self.send(cmd, payload, kind=kind, frame_delay=frame_delay)
        t0 = time.time()
        while time.time() - t0 < timeout:
            for msg in self._inp.iter_pending():
                if msg.type != "sysex":
                    continue
                raw = bytes([0xF0]) + bytes(msg.data) + bytes([0xF7])
                assembled = self._assembler.feed(raw)
                if assembled and assembled["cmd"] == target:
                    return assembled["payload"]
            time.sleep(0.01)
        raise TimeoutError(f"Timed out waiting for SysEx reply 0x{target:08x} (sent 0x{cmd:08x})")

    # ---- Read Operations ----

    def get_firmware_version(self) -> str:
        payload = self.request(CMD_FIRMWARE_VERSION)
        return payload.split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()

    def get_current_preset_index(self) -> int:
        payload = self.request(CMD_CURRENT_PRESET)
        return struct.unpack_from("<I", payload, 0)[0]

    def get_preset(self, slot: str | int) -> tuple[int, Preset]:
        idx = slot_label_to_index(slot, self.slots_per_bank)
        payload = self.request(CMD_PRESET_DUMP, struct.pack("<I", idx), expect_cmd=CMD_PRESET_DUMP, kind=0x11, timeout=4.0)
        ret_idx = struct.unpack_from("<I", payload, 0)[0]
        return ret_idx, Preset.from_tlv(payload[4:])

    def get_preset_list(self) -> list[dict[str, Any]]:
        payload = self.request(CMD_PRESET_LIST, timeout=5.0)
        # Format: u16 order[300] (600 B), char name[300][17] (5100 B), ...
        results: list[dict[str, Any]] = []
        if len(payload) < 600 + 300 * 17:
            return results
        for idx in range(300):
            raw_name = payload[600 + idx * 17 : 600 + (idx + 1) * 17]
            name = raw_name.split(b"\x00", 1)[0].split(b"\xff", 1)[0].decode("utf-8", errors="replace").strip()
            results.append(
                {
                    "index": idx,
                    "slot": index_to_slot_label(idx, self.slots_per_bank),
                    "name": name,
                }
            )
        return results

    def get_user_ir_names(self) -> list[dict[str, Any]]:
        payload = self.request(CMD_USER_IR_NAMES, timeout=3.0)
        names: list[dict[str, Any]] = []
        count = len(payload) // 32
        for i in range(count):
            raw = payload[i * 32 : (i + 1) * 32]
            name = raw.split(b"\x00", 1)[0].split(b"\xff", 1)[0].decode("utf-8", errors="replace").strip()
            if name:
                names.append({"slot": i + 1, "alg_code": f"0x{0x0A100000 + i:08x}", "name": name})
        return names

    def get_nam_names(self) -> list[dict[str, Any]]:
        payload = self.request(CMD_NAM_NAMES, timeout=3.0)
        names: list[dict[str, Any]] = []
        # 30 slots * 17 bytes = 510 bytes (+ 30 trailing flag bytes = 540 bytes)
        for i in range(30):
            off = i * 17
            if off + 17 > len(payload):
                break
            raw = payload[off : off + 17]
            name = raw.split(b"\x00", 1)[0].split(b"\xff", 1)[0].decode("utf-8", errors="replace").strip()
            if name:
                names.append({"slot": i + 1, "alg_code": f"0x{0x10000000 + i:08x}", "name": name})
        return names

    # ---- Write Operations ----

    def select_preset(self, slot: str | int) -> int:
        idx = slot_label_to_index(slot, self.slots_per_bank)
        self.send(CMD_CURRENT_PRESET, struct.pack("<I", idx), kind=0x12)
        return idx

    def set_scene(self, scene: int) -> None:
        self.send(CMD_CURRENT_SCENE, struct.pack("<B", scene & 0xFF), kind=0x12)
        time.sleep(0.05)

    def set_block_alg(self, slot: int, module_index: int, alg_code: int, enabled: bool = True) -> None:
        payload = struct.pack("<BBIB", slot & 0xFF, module_index & 0xFF, alg_code & 0xFFFFFFFF, 1 if enabled else 0)
        self.send(CMD_SET_BLOCK_ALG, payload, kind=0x12)
        time.sleep(0.08)

    def clear_block_live(self, slot: int) -> None:
        self.set_block_alg(slot, 0xFF, 0xFFFFFFFF, enabled=False)

    def set_block_param_live(self, slot: int, param_id: int, value: float) -> None:
        payload = struct.pack("<HHf", slot & 0xFFFF, param_id & 0xFFFF, float(value))
        self.send(CMD_SET_BLOCK_PARAM, payload, kind=0x12)
        time.sleep(0.015)

    def set_scene_states_live(self, scene: int, enabled_12: list[bool]) -> None:
        payload = struct.pack("<B", scene & 0xFF) + bytes(1 if e else 0 for e in enabled_12[:12])
        self.send(CMD_SET_SCENE_STATES, payload, kind=0x12)
        time.sleep(0.03)

    def set_scene_name_live(self, scene: int, name: str) -> None:
        name_bytes = name.encode("ascii", errors="replace")[:7].ljust(8, b"\x00")
        payload = struct.pack("<I", scene) + name_bytes
        self.send(CMD_SET_SCENE_NAME, payload, kind=0x12)
        time.sleep(0.03)

    def set_scene_volume_live(self, scene: int, volume: int) -> None:
        payload = struct.pack("<HH", scene, max(0, min(100, int(volume))))
        self.send(CMD_SET_SCENE_VOL, payload, kind=0x12)
        time.sleep(0.02)

    def set_scene_tempo_live(self, scene: int, bpm: int) -> None:
        payload = struct.pack("<HH", scene, max(40, min(300, int(bpm))))
        self.send(CMD_SET_SCENE_BPM, payload, kind=0x12)
        time.sleep(0.02)

    def set_chain_order_live(self, order_12: list[int]) -> None:
        self.send(CMD_CHAIN_REORDER, bytes(order_12[:12]), kind=0x12)
        time.sleep(0.05)

    def set_chain_io_live(self, chain: int, io_code: int) -> None:
        """Set live chain I/O routing (e.g. chain=1, io_code=5 for Chain A->B serial; chain=0, io_code=2 for USB Re-Amp)."""
        self.send(CMD_CHAIN_IO, struct.pack("<hh", chain, io_code), kind=0x12)
        time.sleep(0.08)

    def get_slot_dsp_headroom(self, slot: int) -> float:
        """Query live remaining DSP headroom for a single effect slot (0..11) via 0x010a0003."""
        resp = self.request(
            CMD_DSP_TELEMETRY,
            struct.pack("<I", slot),
            expect_cmd=CMD_DSP_TELEMETRY,
            kind=0x11,
            timeout=2.5,
        )
        if len(resp) >= 8:
            return round(float(struct.unpack_from("<If", resp, 0)[1]), 1)
        return 0.0

    def check_dsp_live(self, active_slots: list[int]) -> dict[int, float]:
        """Query live DSP headroom across all specified active slots."""
        time.sleep(0.15)
        return {s: self.get_slot_dsp_headroom(s) for s in active_slots}

    def set_footswitches_live(self, fs_codes: list[int]) -> None:
        """Assign footswitch click functions (e.g. [27, 28, 29, 30] for Scene 1..4)."""
        self.send(CMD_FS_SET, bytes(c & 0xFF for c in fs_codes), kind=0x12)
        time.sleep(0.08)

    def set_exp_volume_live(self, exp: int = 0, target: int = 0, min_val: float = 0.0, max_val: float = 100.0) -> None:
        """Assign EXP pedal target to Patch Volume (slot=0x0C)."""
        # 0x01060002: u8 exp, u8 target, u8 slot, u8 category, u32 alg, u8 param
        self.send(CMD_EXP_TARGET, struct.pack("<BBBBIB", exp, target, 0x0C, 0xFF, 0xFFFFFFFF, 0xFF), kind=0x12)
        time.sleep(0.05)
        # 0x01060003: u16 exp, u16 target, f32 min, f32 max, f32 curve (0=Line), f32 autoOff, f32 offTime
        self.send(CMD_EXP_RANGE, struct.pack("<HHfffff", exp, target, min_val, max_val, 0.0, 0.0, 600.0), kind=0x12)
        time.sleep(0.05)

    def set_exp_block_param_live(
        self,
        chain_pos: int,
        module_index: int,
        alg_code: int,
        param_id: int,
        exp: int = 0,
        target: int = 0,
        min_val: float = 0.0,
        max_val: float = 100.0,
        auto_off: bool = True,
        off_time_ms: float = 600.0,
    ) -> None:
        """Assign EXP pedal to a block parameter (e.g. Wah Position with Auto-OFF)."""
        self.send(
            CMD_EXP_TARGET,
            struct.pack("<BBBBIB", exp, target, chain_pos & 0xFF, module_index & 0xFF, alg_code & 0xFFFFFFFF, param_id & 0xFF),
            kind=0x12,
        )
        time.sleep(0.05)
        self.send(
            CMD_EXP_RANGE,
            struct.pack("<HHfffff", exp, target, min_val, max_val, 0.0, 1.0 if auto_off else 0.0, off_time_ms),
            kind=0x12,
        )
        time.sleep(0.05)

    def save_preset_live(self, slot: str | int, name: str) -> None:
        idx = slot_label_to_index(slot, self.slots_per_bank)
        name_bytes = name.encode("ascii", errors="replace")[:16].ljust(17, b"\x00")
        payload = struct.pack("<I", idx) + name_bytes
        self.send(CMD_SAVE_PRESET, payload, kind=0x12)
        time.sleep(0.5)

    def backup_slot_to_file(self, slot: str | int, backup_dir: str | Path) -> str:
        idx = slot_label_to_index(slot, self.slots_per_bank)
        label = index_to_slot_label(idx, self.slots_per_bank)
        _, prev_preset = self.get_preset(idx)
        bdir = Path(backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        bfile = bdir / f"{ts}_{label}_{re.sub(r'[^A-Za-z0-9_-]+', '_', prev_preset.name or 'Empty')}.prst"
        prev_preset.to_prst(bfile)
        return str(bfile)

    def import_preset(
        self,
        slot: str | int,
        preset: Preset,
        backup_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        idx = slot_label_to_index(slot, self.slots_per_bank)
        label = index_to_slot_label(idx, self.slots_per_bank)

        backup_path: str | None = None
        if backup_dir:
            backup_path = self.backup_slot_to_file(idx, backup_dir)

        payload = struct.pack("<I", idx) + preset.to_tlv()
        ack = self.request(CMD_PRESET_IMPORT, payload, expect_cmd=CMD_ACK, kind=0x12, timeout=6.0, frame_delay=0.04)
        ack_cmd, ack_ok, ack_num = struct.unpack_from("<III", ack, 0) if len(ack) >= 12 else (0, 0, 0)
        return {
            "slot": label,
            "index": idx,
            "name": preset.name,
            "ack_ok": bool(ack_ok == 1),
            "ack_cmd": f"0x{ack_cmd:08x}",
            "ack_num": ack_num,
            "backup_saved": backup_path,
        }

    def upload_nam(self, nam_slot: int, name: str, namb_bytes: bytes) -> dict[str, Any]:
        """Upload a converted .namb binary directly to NAM slot 1..30 on the Ampero II."""
        if not (1 <= nam_slot <= 30):
            raise ValueError("nam_slot must be 1..30")
        slot_idx = nam_slot - 1
        name_bytes = name.encode("ascii", errors="replace")[:16].ljust(16, b"\x00")
        body = struct.pack("<I", slot_idx) + name_bytes + struct.pack("<II", 0, 1) + namb_bytes
        checksum = sum(body) & 0xFFFF
        payload = struct.pack("<I", checksum) + body
        ack = self.request(CMD_NAM_UPLOAD, payload, expect_cmd=CMD_ACK, kind=0x12, timeout=15.0, frame_delay=0.04)
        ack_cmd, ack_ok, ack_num = struct.unpack_from("<III", ack, 0) if len(ack) >= 12 else (0, 0, 0)
        return {
            "nam_slot": nam_slot,
            "alg_code": f"0x{0x10000000 + slot_idx:08x}",
            "name": name[:16],
            "namb_size": len(namb_bytes),
            "ack_ok": bool(ack_ok == 1),
            "ack_cmd": f"0x{ack_cmd:08x}",
            "ack_num": ack_num,
        }

    def delete_nam(self, nam_slot: int) -> dict[str, Any]:
        """Delete a NAM capture from slot 1..30 on the Ampero II."""
        if not (1 <= nam_slot <= 30):
            raise ValueError("nam_slot must be 1..30")
        slot_idx = nam_slot - 1
        self.send(CMD_NAM_DELETE, struct.pack("<I", slot_idx), kind=0x12)
        time.sleep(0.5)
        remaining = {n["slot"]: n["name"] for n in self.get_nam_names()}
        return {
            "nam_slot": nam_slot,
            "deleted": nam_slot not in remaining,
            "remaining_count": len(remaining),
            "free_slots": [s for s in range(1, 31) if s not in remaining],
        }
