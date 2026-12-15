"""Unit tests for v0.2.0 MCP tool registrations and SysEx command constants."""

import pytest

from ampero2_mcp import server, sysex


def test_v02_sysex_constants():
    assert sysex.CMD_CHAIN_IO == 0x01050001
    assert sysex.CMD_DSP_TELEMETRY == 0x010A0003
    assert sysex.CMD_NAM_DELETE == 0x08000001


def test_delete_nam_slot_bounds():
    dev = sysex.AmperoDevice()
    with pytest.raises(ValueError):
        dev.delete_nam(0)
    with pytest.raises(ValueError):
        dev.delete_nam(31)


def test_new_mcp_tools_exist():
    expected_tools = [
        "ampero_status",
        "ampero_search_algorithms",
        "ampero_list_presets",
        "ampero_list_user_irs",
        "ampero_list_nam_slots",
        "ampero_read_preset",
        "ampero_inspect_prst_file",
        "ampero_edit_preset",
        "ampero_create_preset",
        "ampero_measure_lufs",
        "ampero_nam_loudness",
        "ampero_upload_nam",
        "ampero_delete_nam",
        "ampero_check_dsp",
        "ampero_audit_unused",
        "ampero_set_footswitches",
        "ampero_set_exp",
        "ampero_export_backup",
        "ampero_reamp_level_preset",
        "tone3000_login",
        "tone3000_search",
        "tone3000_trending",
        "tone3000_download_nam",
    ]
    for name in expected_tools:
        assert hasattr(server, name), f"Missing MCP tool function: {name}"
        assert callable(getattr(server, name))
