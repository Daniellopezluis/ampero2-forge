"""Unit tests for Ampero II SysEx framing, checksum, and slot-label conversion."""

import pytest

from ampero2_mcp.sysex import (
    FrameAssembler,
    encode_sysex,
    index_to_slot_label,
    slot_label_to_index,
)


def test_slot_label_roundtrip():
    assert slot_label_to_index("A01-1") == 0
    assert slot_label_to_index("A42-1") == 164
    assert slot_label_to_index("A42-2") == 165
    assert slot_label_to_index("A45-1") == 176
    assert index_to_slot_label(0) == "A01-1"
    assert index_to_slot_label(165) == "A42-2"
    assert index_to_slot_label(176) == "A45-1"


def test_sysex_encode_and_reassemble_roundtrip():
    payload = bytes((i * 37 + 13) & 0xFF for i in range(500))
    frames = encode_sysex(0x01000001, payload, kind=0x12)
    assert len(frames) >= 2
    asm = FrameAssembler()
    result = None
    for f in frames:
        assert f[0] == 0xF0 and f[-1] == 0xF7
        res = asm.feed(f)
        if res is not None:
            result = res
    assert result is not None
    assert result["cmd"] == 0x01000001
    assert result["kind"] == 0x12
    assert result["payload"] == payload
