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
    assert "--deep not run" in result.output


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
    monkeypatch.setattr(
        cli_module, "_build_judge_client",
        lambda *a, **kw: (_RecordedClient(fixture_raw), "test-model"),
    )
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep"])
    assert result.exit_code == 0
    assert "Explains the material composition gap." in result.output
    assert "not a deterministic fact" in result.output
    assert "--deep not run" not in result.output


def test_deep_flag_without_api_key_fails_cleanly(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep"])
    assert result.exit_code != 0
    assert "NVIDIA_API_KEY" in str(result.output) + str(result.exception)


def test_cli_source_never_defines_an_api_key_option():
    # Structural proof, same technique as
    # tests/deep/test_offline_by_default.py::test_the_judge_never_leaks_into_the_default_path:
    # read the actual source, not behavior, so a future edit can't
    # accidentally reintroduce the 4th secret-leak vector. --judge-key-env
    # is deliberately named without the "api-key"/"api_key" substring so
    # this assertion stays meaningful without carving out an exception for
    # a flag that only ever carries an ENV VAR NAME, never a key value.
    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    assert "api-key" not in source.lower()
    lowered = source.lower()
    for env_name in ("nvidia_api_key", "openai_api_key", "anthropic_api_key"):
        lowered = lowered.replace(env_name, "")
    assert "api_key" not in lowered


def test_judge_key_env_flag_name_never_reads_a_key_value_directly():
    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    assert "--judge-key-env" in source
    assert "--judge-api-key" not in source  # no flag shaped like "give me the key"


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
    monkeypatch.setattr(
        cli_module, "_build_judge_client",
        lambda *a, **kw: (_RecordedClient(recorded["raw_response"]), recorded["model"]),
    )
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
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("simulated client construction failure")),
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


# --- Provider-agnostic --deep: dispatcher + model= threading fix ---


def test_judge_model_is_threaded_into_the_json_report(monkeypatch):
    # Regression test for the bug found while auditing NVIDIA coupling:
    # _run_judge previously called judge_candidates(...) without model=,
    # so JudgeVerdict.model (and therefore the JSON report's judge_model
    # field) was always "" on a real --deep run, never the actual model.
    fixture_raw = (
        '{"ranked": [{"candidate_id": "eqJFQeSBVN0=->A7q1eZKnnSo=", "rank": 1, '
        '"semantic_relevance": 1.0, "reasoning": "r"}], "decisive": true, "abstention_reason": null}'
    )
    monkeypatch.setattr(
        cli_module, "_build_judge_client",
        lambda *a, **kw: (_RecordedClient(fixture_raw), "test-model-xyz"),
    )
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep", "--json"])
    parsed = json.loads(result.output)
    assert parsed["judge_model"] == "test-model-xyz"


def test_judge_provider_openai_dispatches_to_openai_compat_client(monkeypatch):
    calls = {}

    class _FakeOpenAICompat:
        def __init__(self, base_url, model, api_key_env):
            calls["base_url"], calls["model"], calls["api_key_env"] = base_url, model, api_key_env
            self.model = model

        def complete(self, prompt):
            return '{"ranked": [], "decisive": false, "abstention_reason": "test"}'

    monkeypatch.setattr("perpetrator.deep.openai_compat.OpenAICompatJudgeClient", _FakeOpenAICompat)
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep", "--judge-provider", "openai"])
    assert result.exit_code == 0
    assert calls["api_key_env"] == "OPENAI_API_KEY"


def test_judge_custom_provider_requires_base_url_and_key_env():
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep", "--judge-provider", "my-local-server"])
    assert result.exit_code != 0
    assert "judge-base-url" in str(result.output) + str(result.exception)


def test_judge_anthropic_provider_requires_explicit_model():
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep", "--judge-provider", "anthropic"])
    assert result.exit_code != 0
    assert "judge-model" in str(result.output) + str(result.exception)


def test_perp_analyze_without_deep_makes_zero_network_calls_regardless_of_provider_flag(no_network):
    # --judge-provider is parsed even when --deep is absent; no client must
    # ever be constructed unless --deep is actually passed.
    result = runner.invoke(app, ["analyze", str(TRACE), "--judge-provider", "openai"])
    assert result.exit_code == 0
    assert "beryllium prism" in result.output
