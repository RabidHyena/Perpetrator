from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from perpetrator.cli import app

runner = CliRunner()
TRACE = Path(__file__).resolve().parents[2] / "research" / "week5" / "langgraph_chain_inject_live_trace.json"


def test_analyze_terminal_output_matches_reporter_shape():
    result = runner.invoke(app, ["analyze", str(TRACE)])
    assert result.exit_code == 0
    assert "[CANDIDATE] context_corruption" in result.output
    assert "beryllium prism" in result.output
    assert "--deep не запускался" in result.output


def test_analyze_json_flag_emits_valid_versioned_json():
    result = runner.invoke(app, ["analyze", str(TRACE), "--json"])
    assert result.exit_code == 0
    parsed = json.loads(result.output)
    assert parsed["schema_version"] == 1
    assert "loop_findings" in parsed
    assert "corruption_candidates" in parsed
    assert parsed["judge_ran"] is False


def test_analyze_json_includes_engine_version_and_parsing_config():
    result = runner.invoke(app, ["analyze", str(TRACE), "--json"])
    parsed = json.loads(result.output)
    assert parsed["engine_version"]  # non-empty, e.g. "0.1.0"
    assert parsed["config"] is not None
    assert "parsing" in parsed["config"]


def test_analyze_output_flag_writes_to_file_not_stdout(tmp_path):
    out_file = tmp_path / "report.txt"
    result = runner.invoke(app, ["analyze", str(TRACE), "--output", str(out_file)])
    assert result.exit_code == 0
    assert result.output.strip() == ""  # nothing on stdout when --output is used
    assert out_file.exists()
    assert "[CANDIDATE] context_corruption" in out_file.read_text(encoding="utf-8")


def test_analyze_missing_trace_file_fails_cleanly():
    result = runner.invoke(app, ["analyze", "/no/such/trace.json"])
    assert result.exit_code != 0
