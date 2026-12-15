"""Unit tests for NAM LUFS loudness analysis and output compensation."""

import json
from pathlib import Path
import pytest

from ampero2_mcp.loudness import analyze_nam_file, compute_output_db


def test_compute_output_db():
    assert compute_output_db(-26.76, target_lufs=-18.5) == 8.5
    assert compute_output_db(-18.5, target_lufs=-18.5) == 0.0
    assert compute_output_db(-50.0, target_lufs=-18.5) == 20.0
    assert compute_output_db(10.0, target_lufs=-18.5) == -20.0


def test_analyze_nam_file(tmp_path: Path):
    sample = tmp_path / "sample_a2.nam"
    sample.write_text(
        json.dumps(
            {
                "version": "0.7.0",
                "architecture": "SlimmableContainer",
                "sample_rate": 48000,
                "metadata": {"loudness": -26.76},
            }
        ),
        encoding="utf-8",
    )
    info = analyze_nam_file(sample)
    assert info["architecture"] == "SlimmableContainer"
    assert info["loudness_lufs"] == pytest.approx(-26.76, abs=0.1)
    assert info["recommended_output_db"] == 8.5
