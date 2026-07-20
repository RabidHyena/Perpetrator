from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.cli import app
from perpetrator.deep.judge import judge_candidates as _judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.report.terminal import render_terminal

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


# --- Gate 1: perp analyze matches a direct Reporter call, byte-for-byte ---

FIXTURE = Path(__file__).resolve().parents[2] / "research" / "week5" / "fixtures" / "chain_inject_verdict.json"


def test_perp_analyze_without_deep_matches_direct_reporter_call():
    result = runner.invoke(app, ["analyze", str(TRACE)])
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, cli_module._combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    expected = render_terminal(merged)
    assert result.output.rstrip("\n") == expected.rstrip("\n")


def test_perp_analyze_with_deep_matches_direct_reporter_call(monkeypatch):
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    monkeypatch.setattr(cli_module, "_build_judge_client", lambda: _RecordedClient(recorded["raw_response"]))
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep"])

    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, cli_module._combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    verdict = _judge_candidates(
        merged.corruption_candidates, recorded["failure_description"],
        _RecordedClient(recorded["raw_response"]), model=recorded["model"],
    )
    expected = render_terminal(merged, verdict)
    assert result.output.rstrip("\n") == expected.rstrip("\n")


# --- Gate 2: offline invariant through the full CLI path + key discipline ---

@pytest.fixture
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("perp analyze (no --deep) made a network call -- spec 4.8 violated")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def test_perp_analyze_without_deep_makes_zero_network_calls(no_network):
    result = runner.invoke(app, ["analyze", str(TRACE)])
    assert result.exit_code == 0
    assert "beryllium prism" in result.output


def test_env_key_value_never_appears_in_output_even_on_failure(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-FAKEenvkeyThatMustNeverLeak1234567890")
    monkeypatch.setattr(
        cli_module, "_build_judge_client",
        lambda: (_ for _ in ()).throw(RuntimeError("simulated client construction failure")),
    )
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep"])
    assert "nvapi-FAKEenvkeyThatMustNeverLeak1234567890" not in result.output
    assert "nvapi-FAKEenvkeyThatMustNeverLeak1234567890" not in str(result.exception)


# --- Gate 5: --output receives the same (already redacted) text as stdout ---

def test_output_file_is_redacted_same_as_stdout(tmp_path):
    out_file = tmp_path / "report.txt"
    stdout_result = runner.invoke(app, ["analyze", str(TRACE)])
    file_result = runner.invoke(app, ["analyze", str(TRACE), "--output", str(out_file)])
    assert file_result.exit_code == 0
    assert out_file.read_text(encoding="utf-8").rstrip("\n") == stdout_result.output.rstrip("\n")
