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


import perpetrator.cli as cli_module


class _RecordedClient:
    def __init__(self, raw: str) -> None:
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def test_deep_flag_uses_injected_client_and_shows_reasoning(monkeypatch):
    fixture_raw = (
        '{"ranked": [{"candidate_id": "eqJFQeSBVN0=->A7q1eZKnnSo=", "rank": 1, '
        '"semantic_relevance": 1.0, "reasoning": "Explains the material composition gap."}], '
        '"decisive": true, "abstention_reason": null}'
    )
    monkeypatch.setattr(cli_module, "_build_judge_client", lambda: _RecordedClient(fixture_raw))
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep"])
    assert result.exit_code == 0
    assert "Explains the material composition gap." in result.output
    assert "не детерминированный факт" in result.output
    assert "--deep не запускался" not in result.output


def test_deep_flag_without_api_key_fails_cleanly(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep"])
    assert result.exit_code != 0
    assert "NVIDIA_API_KEY" in str(result.output) + str(result.exception)


def test_cli_source_never_defines_an_api_key_option():
    # Structural proof, same technique as
    # tests/deep/test_offline_by_default.py::test_the_judge_never_leaks_into_the_default_path:
    # read the actual source, not behavior, so a future edit can't
    # accidentally reintroduce the 4th secret-leak vector.
    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    assert "api-key" not in source.lower()
    assert "api_key" not in source.lower().replace("nvidia_api_key", "")
