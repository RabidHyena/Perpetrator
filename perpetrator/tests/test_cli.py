from __future__ import annotations

import builtins
import json
import re
import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.cli import app
import perpetrator.cli as cli_module
from perpetrator.deep.judge import judge_candidates as _judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.report.terminal import render_terminal

runner = CliRunner()
TRACE = Path(__file__).parent / "fixtures" / "langgraph_chain_inject_live_trace.json"


def test_analyze_terminal_output_matches_reporter_shape():
    result = runner.invoke(app, ["analyze", str(TRACE)])
    assert result.exit_code == 0
    assert "[CANDIDATE] context_corruption" in result.output
    assert "beryllium prism" in result.output
    assert "--deep (optional LLM ranking) was not run." in result.output


def test_analyze_json_flag_emits_valid_versioned_json():
    result = runner.invoke(app, ["analyze", str(TRACE), "--json"])
    assert result.exit_code == 0
    parsed = json.loads(result.output)
    assert parsed["schema_version"] == 3
    assert "loop_findings" in parsed
    assert "corruption_candidates" in parsed
    assert "lost_requirements" in parsed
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
    assert "--deep (optional LLM ranking) was not run." not in result.output
    assert "[EXPERIMENTAL]" in result.output  # Task 2: judge output is explicitly marked experimental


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


# --- the 4th secret-leak vector (a key passed in argv, visible in process
# --- listings) guarded by SHAPE, not by one hardcoded spelling

_SECRET_WORDS = ("key", "secret", "token", "password", "passwd", "credential", "auth")


def _secret_shaped_flags(flags: set[str]) -> list[str]:
    """Flags that look like they receive a credential VALUE.

    The rule: a flag may reference a credential only by naming the
    environment variable that holds it -- suffix "-env" -- never by taking
    the value itself. That is what makes --judge-key-env legitimate while
    --judge-key, --api-key or --judge-secret are not, without special-casing
    any single spelling."""
    return sorted(f for f in flags if any(w in f for w in _SECRET_WORDS) and not f.endswith("-env"))


def _declared_flags(source: str) -> set[str]:
    return set(re.findall(r'"(--[a-z0-9][a-z0-9-]*)"', source))


def test_the_secret_shaped_flag_detector_actually_fires():
    """A guard that has never been shown to catch anything is not a guard.
    Pin the detector against synthetic offenders, so the assertion below is
    known to mean something rather than being vacuously true."""
    offenders = {"--api-key", "--judge-secret", "--judge-token", "--auth-token", "--password", "--judge-key"}
    assert _secret_shaped_flags(offenders) == sorted(offenders)

    legitimate = {"--judge-key-env", "--deep", "--json", "--output", "--judge-provider", "--judge-base-url"}
    assert _secret_shaped_flags(legitimate) == []


# --- flag/provider combinations: an incompatible pair must produce an
# --- EXPLICIT error naming the right thing, never silence and never a
# --- different variable than the one the user actually named

def test_nvidia_honours_judge_key_env_instead_of_silently_using_its_own(monkeypatch):
    """Every other provider path honours --judge-key-env; nvidia used to
    ignore it and then report that NVIDIA_API_KEY was missing -- naming a
    variable the user never mentioned. Worse than a no-op: actively
    misleading."""
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("MY_OTHER_KEY", raising=False)

    with pytest.raises(RuntimeError) as exc:
        cli_module._build_judge_client("nvidia", None, None, "MY_OTHER_KEY")
    assert "MY_OTHER_KEY" in str(exc.value), "the error must name the env var the user asked for"
    assert "NVIDIA_API_KEY" not in str(exc.value)

    monkeypatch.setenv("MY_OTHER_KEY", "present")
    client, _ = cli_module._build_judge_client("nvidia", None, None, "MY_OTHER_KEY")
    assert client.model  # built successfully off the caller's env var


def test_nvidia_still_defaults_to_its_own_key_env_when_none_is_given(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    with pytest.raises(RuntimeError) as exc:
        cli_module._build_judge_client("nvidia", None, None, None)
    assert "NVIDIA_API_KEY" in str(exc.value)


def test_anthropic_rejects_judge_base_url_instead_of_ignoring_it():
    """The Anthropic SDK is not OpenAI-wire-compatible and takes no base_url
    here, so accepting the flag silently would let a user believe they were
    talking to their proxy while every request went to api.anthropic.com."""
    result = runner.invoke(
        app, ["analyze", str(TRACE), "--deep", "--judge-provider", "anthropic",
              "--judge-model", "claude-x", "--judge-base-url", "https://my-proxy.example/v1"],
    )
    assert result.exit_code != 0
    combined = str(result.output) + str(result.exception)
    assert "judge-base-url" in combined
    assert "anthropic" in combined


def test_custom_provider_requires_an_explicit_judge_model(monkeypatch):
    """anthropic already refused to invent a model; the custom path did not,
    and passed model=None down into the request instead."""
    monkeypatch.setenv("MY_KEY", "present")
    result = runner.invoke(
        app, ["analyze", str(TRACE), "--deep", "--judge-provider", "my-local-vllm",
              "--judge-base-url", "http://localhost:8000/v1", "--judge-key-env", "MY_KEY"],
    )
    assert result.exit_code != 0
    assert "judge-model" in str(result.output) + str(result.exception)


def test_custom_base_url_without_key_env_names_the_missing_flag(monkeypatch):
    """Previously untested branch: the existing test passed neither flag, so
    it always failed on the base-url check and never reached this one."""
    result = runner.invoke(
        app, ["analyze", str(TRACE), "--deep", "--judge-provider", "my-local-vllm",
              "--judge-base-url", "http://localhost:8000/v1", "--judge-model", "some-model"],
    )
    assert result.exit_code != 0
    assert "judge-key-env" in str(result.output) + str(result.exception)


def test_no_cli_option_can_ever_receive_a_raw_secret_value():
    """Stronger than asserting the absence of one spelling ("--api-key"):
    ANY flag shaped like it takes a credential value fails this, including
    ones nobody has thought of yet (--judge-secret, --auth-token, ...)."""
    flags = _declared_flags(Path(cli_module.__file__).read_text(encoding="utf-8"))
    assert "--deep" in flags, "sanity: the flag extractor really found the CLI's options"
    assert _secret_shaped_flags(flags) == [], "a CLI flag appears to accept a secret VALUE; use a *-env flag instead"


# --- Gate 1: perp analyze matches a direct Reporter call, byte-for-byte ---

FIXTURE = Path(__file__).parent / "fixtures" / "chain_inject_verdict.json"


def _lost_requirements_for(merged, events_by_id):
    """Mirrors cli.py's analyze() exactly, so Gate 1 below is a true parity
    check of everything analyze() threads into render_terminal -- not just
    judge_verdicts, now that lost_requirements is threaded too (Task 2)."""
    from perpetrator.detectors.candidates import group_by_failure
    from perpetrator.detectors.lost_requirements import trace_lost_requirements

    return [
        trace_lost_requirements(
            group, cli_module._full_failure_text(failure_id, group, events_by_id), events_by_id,
        )
        for failure_id, group in group_by_failure(merged.corruption_candidates)
    ]


def test_perp_analyze_without_deep_matches_direct_reporter_call():
    result = runner.invoke(app, ["analyze", str(TRACE)])
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, cli_module._combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    events_by_id = {e.id: e for e in events}
    expected = render_terminal(merged, lost_requirements=_lost_requirements_for(merged, events_by_id))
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
    events_by_id = {e.id: e for e in events}
    verdict = _judge_candidates(
        merged.corruption_candidates, recorded["failure_description"],
        _RecordedClient(recorded["raw_response"]), model=recorded["model"],
    )
    expected = render_terminal(
        merged, [verdict], lost_requirements=_lost_requirements_for(merged, events_by_id),
    )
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
    assert parsed["judge_verdicts"][0]["model"] == "test-model-xyz"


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


# --- the README's quickstart must work verbatim, and a missing optional SDK
# --- must produce a clean CLI-style error, not a raw traceback

def test_openai_is_a_base_dependency_not_an_extra():
    """The first --deep command in the README uses the DEFAULT provider
    (nvidia, over the OpenAI wire protocol), so `openai` sits on the default
    path of a documented command. Behind an extra, `pip install -e .`
    followed by the README's own --deep line dies on ModuleNotFoundError.
    Pinned as a test because it is a packaging decision a future edit could
    silently undo -- not a style preference."""
    pyproject = (Path(cli_module.__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
    base = pyproject.split("[project.optional-dependencies]")[0]
    assert "openai" in base, "openai must be a base dependency: the default --deep provider needs it"


def test_missing_optional_provider_sdk_fails_cleanly_not_with_a_traceback(monkeypatch):
    """anthropic is (correctly) an extra -- it is only reachable via an
    explicit --judge-provider anthropic, never the default path. Choosing it
    without the extra installed must name the install command, not dump a
    ModuleNotFoundError traceback at the user."""
    real_import = builtins.__import__

    def without_anthropic(name, *args, **kwargs):
        if name.split(".")[0] == "anthropic":
            raise ModuleNotFoundError("No module named 'anthropic'", name="anthropic")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_anthropic)
    result = runner.invoke(
        app, ["analyze", str(TRACE), "--deep", "--judge-provider", "anthropic", "--judge-model", "claude-x"]
    )

    assert result.exit_code != 0
    assert not isinstance(result.exception, ModuleNotFoundError), "raw traceback reached the user"
    combined = str(result.output) + str(result.exception)
    assert "deep-anthropic" in combined, "the error must name the extra to install"
    assert "pip install" in combined


def _d2_candidate(source: str, recipient: str, failure: str, tail: list[str] | None = None):
    """A D2-shaped hypothesis: chain = [source] + path(recipient -> failure),
    with `tail` standing in for the extra events merge_hypotheses concatenates
    onto a merged group's chain."""
    from perpetrator.models import Evidence, RootCauseHypothesis

    return RootCauseHypothesis(
        chain=[source, recipient, failure] + (tail or []),
        failure_type="context_corruption",
        confidence=0.5,
        narrative="n",
        evidence=[
            Evidence(event_id=source, quote="carried", field="outputs"),
            Evidence(event_id=failure, quote="status=ok outcome=failure", field="outcome"),
            Evidence(event_id=source, quote="the lost part", field="lost_content"),
        ],
        detector="context_corruption",
    )


def test_failure_description_reads_the_failure_evidence_not_the_chain_tail():
    """merge_hypotheses concatenates chains, so a merged candidate's last chain
    element is routinely not a failure event. Measured on
    week2-run-10-jobqueue.json: 3 real failures before merge, 10 distinct chain
    tails after -- which made --deep refuse a trace it should have accepted."""
    from perpetrator.cli import _generic_failure_description

    merged_shaped = _d2_candidate("src", "recipient", "boom", tail=["other_src", "other_recipient"])
    assert merged_shaped.chain[-1] != "boom"  # the shape that used to be misread

    assert _generic_failure_description("boom", [merged_shaped]) == "status=ok outcome=failure"


def test_failure_description_computed_independently_per_group_no_longer_refuses():
    """The multi-failure refusal is gone: group_by_failure already partitions
    candidates by the failure they reach, so each group's description is
    derived from that group alone -- two distinct failures across groups
    never raises."""
    from perpetrator.cli import _generic_failure_description

    group_one = [_d2_candidate("s1", "r1", "boom_one")]
    group_two = [_d2_candidate("s2", "r2", "boom_two")]

    assert _generic_failure_description("boom_one", group_one) == "status=ok outcome=failure"
    assert _generic_failure_description("boom_two", group_two) == "status=ok outcome=failure"


def test_failure_description_does_not_invent_a_failure_when_none_is_cited():
    from perpetrator.cli import _generic_failure_description
    from perpetrator.models import RootCauseHypothesis

    uncited = RootCauseHypothesis(
        chain=["a", "b"], failure_type="context_corruption", confidence=0.5,
        narrative="n", evidence=[], detector="third_party",
    )
    assert "No candidate carries a failure Evidence entry" in _generic_failure_description(None, [uncited])


# --- Task 2: judge each failure group; report per group ---

CORPUS_TWO_FAILURE_TRACE = (
    Path(__file__).parent.parent.parent / "datasets" / "noob-corpus-v1" / "week2-fix-4-wordcount-inject.json"
)


def test_run_judge_calls_client_once_per_group_and_returns_verdicts_in_group_order(monkeypatch):
    calls = []

    class _CountingClient:
        def complete(self, prompt: str) -> str:
            calls.append(prompt)
            return '{"ranked": [], "decisive": false, "abstention_reason": "stub"}'

    monkeypatch.setattr(cli_module, "_build_judge_client", lambda *a, **kw: (_CountingClient(), "test-model"))

    group_one = [_d2_candidate("s1", "r1", "boom_one")]
    group_two = [_d2_candidate("s2", "r2", "boom_two")]
    verdicts = cli_module._run_judge(group_one + group_two, "nvidia", None, None, None)

    assert len(calls) == 2
    assert len(verdicts) == 2
    assert all(v.model == "test-model" for v in verdicts)


def test_identical_prompts_across_groups_hit_the_shared_cache(monkeypatch):
    """Two groups whose candidates and failure description are byte-identical
    (same source/recipient, same lost content, same failure quote -- just a
    different failure event id, which never enters the prompt) must produce
    the same prompt hash: one real client call, the second verdict cached."""
    fixture_raw = (
        '{"ranked": [{"candidate_id": "src->recipient", "rank": 1, '
        '"semantic_relevance": 1.0, "reasoning": "r"}], "decisive": true, "abstention_reason": null}'
    )
    calls = []

    class _CountingClient:
        def complete(self, prompt: str) -> str:
            calls.append(prompt)
            return fixture_raw

    monkeypatch.setattr(cli_module, "_build_judge_client", lambda *a, **kw: (_CountingClient(), "test-model"))

    candidate_1 = _d2_candidate("src", "recipient", "boom_one")
    candidate_2 = _d2_candidate("src", "recipient", "boom_two")
    verdicts = cli_module._run_judge([candidate_1, candidate_2], "nvidia", None, None, None)

    assert len(calls) == 1, "identical prompts across groups must hit the shared cache, not call twice"
    assert len(verdicts) == 2
    assert verdicts[0].cached is False
    assert verdicts[1].cached is True


def test_multi_failure_corpus_trace_no_longer_raises_and_reports_one_verdict_per_group(monkeypatch):
    """week2-fix-4-wordcount-inject.json: 30 D2 candidates across 2 distinct
    downstream failures (measured). This trace shape used to raise
    typer.BadParameter; now it must produce a report with one judge call and
    one JudgeGroupReport per group."""
    calls = []

    class _CountingClient:
        def complete(self, prompt: str) -> str:
            calls.append(prompt)
            return '{"ranked": [], "decisive": false, "abstention_reason": "stub"}'

    monkeypatch.setattr(cli_module, "_build_judge_client", lambda *a, **kw: (_CountingClient(), "test-model"))

    result = runner.invoke(app, ["analyze", str(CORPUS_TWO_FAILURE_TRACE), "--deep", "--json"])

    assert result.exit_code == 0, result.output + str(result.exception)
    parsed = json.loads(result.output)
    assert len(calls) == 2
    assert len(parsed["judge_verdicts"]) == 2


# --- Task: give the judge the real failure text, not status=/outcome= ---
#
# Measured (task-failuretext-brief.md): on week2-fix-4-wordcount-inject.json,
# the judge's own abstention_reason named the old "status=ok outcome=failure"
# description as the reason it could not isolate a candidate -- content-free,
# even though the failing event's own output already holds a rich
# error_summary/report. This section makes _generic_failure_description read
# that text instead.

def test_run_judge_passes_the_failing_events_own_output_into_the_prompt(monkeypatch):
    calls = []

    class _CountingClient:
        def complete(self, prompt: str) -> str:
            calls.append(prompt)
            return '{"ranked": [], "decisive": false, "abstention_reason": "stub"}'

    monkeypatch.setattr(cli_module, "_build_judge_client", lambda *a, **kw: (_CountingClient(), "test-model"))

    events = parse_trace_file(CORPUS_TWO_FAILURE_TRACE).events
    events = apply_outcome_policy(events, cli_module._combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    events_by_id = {e.id: e for e in events}

    cli_module._run_judge(
        merged.corruption_candidates, "nvidia", None, None, None, events_by_id=events_by_id,
    )

    assert len(calls) == 2
    assert all("status=ok outcome=failure" not in p for p in calls), (
        "the old content-free description must no longer be what the judge sees"
    )
    assert any("Docker start error" in p for p in calls), (
        "the failing event's own output text (error_summary) must reach the prompt"
    )


def test_failure_description_uses_the_failing_events_own_output_text():
    from perpetrator.cli import _generic_failure_description

    events = parse_trace_file(CORPUS_TWO_FAILURE_TRACE).events
    events = apply_outcome_policy(events, cli_module._combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    events_by_id = {e.id: e for e in events}

    from perpetrator.detectors.candidates import group_by_failure

    failure_id, group = group_by_failure(merged.corruption_candidates)[0]

    description = _generic_failure_description(failure_id, group, events_by_id)

    assert description != "status=ok outcome=failure"
    assert description == events_by_id[failure_id].outputs.flat_text()[:2000]


def test_failure_description_falls_back_to_status_outcome_when_event_output_is_empty():
    from perpetrator.models import Event, Evidence, Payload, RootCauseHypothesis

    from perpetrator.cli import _generic_failure_description

    empty_output_event = Event(
        id="boom", trace_id="t", parent_id=None, agent="checker", kind="tool_call",
        t_start="2024-01-01T00:00:00Z", t_end="2024-01-01T00:00:01Z",
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None,
        cost_usd=None, status="ok", outcome="failure",
    )
    group = [RootCauseHypothesis(
        chain=["src", "recipient", "boom"], failure_type="context_corruption", confidence=0.5,
        narrative="n",
        evidence=[Evidence(event_id="boom", quote="status=ok outcome=failure", field="outcome")],
        detector="context_corruption",
    )]

    assert _generic_failure_description("boom", group, {"boom": empty_output_event}) == "status=ok outcome=failure"
    # Unknown event id (no events_by_id entry at all) falls back the same way.
    assert _generic_failure_description("boom", group, {}) == "status=ok outcome=failure"
    # No lookup available at all (default) -- today's behaviour, unchanged.
    assert _generic_failure_description("boom", group) == "status=ok outcome=failure"


def test_failure_description_truncates_to_the_documented_bound():
    from perpetrator.models import Event, Payload, PayloadMessage

    from perpetrator.cli import FAILURE_TEXT_MAX_CHARS, _generic_failure_description

    long_text = "x" * (FAILURE_TEXT_MAX_CHARS + 500)
    failing_event = Event(
        id="boom", trace_id="t", parent_id=None, agent="checker", kind="tool_call",
        t_start="2024-01-01T00:00:00Z", t_end="2024-01-01T00:00:01Z",
        inputs=Payload(), outputs=Payload(messages=[PayloadMessage(role="tool", content=long_text)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok", outcome="failure",
    )

    description = _generic_failure_description("boom", [], {"boom": failing_event})
    assert len(description) == FAILURE_TEXT_MAX_CHARS
    assert description == long_text[:FAILURE_TEXT_MAX_CHARS]


# --- Final-review Fix 1: the tracer must see the UNTRUNCATED failure text ---
#
# Measured (final reviewer): on week2-run-8-expense.json, failure group
# 15452b88a8c7c90f's failure text is 2565 chars -- longer than
# FAILURE_TEXT_MAX_CHARS (2000). Truncating it before it reaches
# trace_lost_requirements silently drops 3 identifiers the failure text
# genuinely names (get_exchange_rate, test_exchange, test_exchange.py). The
# judge keeps the 2000-char bound (documented prompt symmetry); the tracer
# must not.

EXPENSE_CORPUS_TRACE = (
    Path(__file__).parent.parent.parent / "datasets" / "noob-corpus-v1" / "week2-run-8-expense.json"
)


def test_analyze_lost_requirements_traces_identifiers_beyond_the_judge_truncation_bound():
    result = runner.invoke(app, ["analyze", str(EXPENSE_CORPUS_TRACE)])
    assert result.exit_code == 0, result.output + str(result.exception)

    lines = result.output.splitlines()
    start = next(i for i, line in enumerate(lines) if line == "Failure 15452b88a8c7c90f (16 candidates)")
    end = next(i for i, line in enumerate(lines[start:], start) if line.startswith("┌"))
    block = "\n".join(lines[start:end])

    assert "get_exchange_rate" in block, (
        "the failure text names get_exchange_rate beyond the judge's 2000-char bound -- "
        "the tracer must see the full text, not a truncated one"
    )
