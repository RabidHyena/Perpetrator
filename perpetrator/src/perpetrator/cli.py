"""perp analyze: the one command wrapping the full pipeline (spec 4.7).

Flags: --deep (opt-in LLM judge) with its provider selection
(--judge-provider/--judge-model/--judge-base-url/--judge-key-env), plus
--json and --output. No --config (calibrated thresholds stay internal
until a real external-tuning need exists), no verbosity (that's Reporter's
job, not a CLI flag)."""
from __future__ import annotations

import sys
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import typer

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.detectors.candidates import FAILURE_EVIDENCE_FIELDS, group_by_failure
from perpetrator.detectors.lost_requirements import LostRequirement, trace_lost_requirements
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.models import Event, JudgeVerdict, RootCauseHypothesis
from perpetrator.report.json_report import render_json
from perpetrator.report.terminal import render_terminal

if TYPE_CHECKING:  # annotations only -- see _build_judge_client's return type
    from perpetrator.deep.judge import JudgeClient

app = typer.Typer()

_OPENAI_PRESET = {
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-4o",
    "key_env": "OPENAI_API_KEY",
}

# Provider SDKs that are NOT installed by default, mapped to the extra that
# supplies them. `openai` is deliberately absent: it is a base dependency
# (the default provider needs it), so it can never be the missing one.
_SDK_EXTRA = {"anthropic": "deep-anthropic"}


@app.callback()
def _callback() -> None:
    """perp: deterministic trace analysis for multi-agent LLM systems.

    Registering this callback is required for typer to keep "analyze" as
    a named subcommand (`perp analyze <trace>`) -- with only one
    @app.command() and no callback, typer collapses to a bare single-
    command CLI (`perp <trace>`, no subcommand name at all), verified
    directly against typer's own get_command() in typer/main.py."""


def _combined_outcome_policy(event: Event) -> Literal["success", "failure"] | None:
    """Both outcome policies this project has ever built, tried in order.
    Safe because they gate on mutually exclusive event.agent values ("qa"
    vs "checker") -- at most one can ever return non-None for a given
    event. A trace from a third, not-yet-adapted framework will correctly
    get outcome=None everywhere, not a wrong guess."""
    return noob_outcome_policy(event) or chain_inject_outcome_policy(event)


def _engine_version() -> str:
    return version("perpetrator")


@app.command()
def analyze(
    trace: Path = typer.Argument(..., exists=True, readable=True, help="Path to a trace JSON file"),
    deep: bool = typer.Option(False, "--deep", help="Run the --deep LLM judge"),
    judge_provider: str = typer.Option(
        "nvidia", "--judge-provider",
        help="nvidia (default, validated) | openai | anthropic | any name + --judge-base-url for a custom OpenAI-compatible endpoint",
    ),
    judge_model: str | None = typer.Option(None, "--judge-model", help="Override the provider's default model"),
    judge_base_url: str | None = typer.Option(
        None, "--judge-base-url", help="OpenAI-compatible endpoint URL, for a custom provider (e.g. local vLLM/Ollama)"
    ),
    judge_key_env: str | None = typer.Option(
        None, "--judge-key-env", help="Env var holding the API key (required for a custom --judge-base-url)"
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit the machine-readable JSON report instead of the terminal report"
    ),
    output: Path | None = typer.Option(
        None, "--output", help="Write the report to this file instead of stdout"
    ),
) -> None:
    try:
        parse_result = parse_trace_file(trace)
    except ValueError as exc:
        # Ingest raises this for a file-level format problem (neither one JSON
        # document nor JSONL). Per-span failures never reach here -- those are
        # already collected into ParseResult.warnings.
        raise typer.BadParameter(str(exc)) from exc
    events = parse_result.events
    events = apply_outcome_policy(events, _combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))

    # Deterministic lost-requirements tracing (Task 2): runs on the DEFAULT
    # path, no flag, no LLM -- reuses the same events_by_id/failure-text
    # plumbing --deep's judge already relies on, computed once per group in
    # group_by_failure order (mirrors how judge_verdicts is threaded below).
    events_by_id = {e.id: e for e in events}
    lost_requirements: list[list[LostRequirement]] = [
        trace_lost_requirements(
            group, _full_failure_text(failure_id, group, events_by_id), events_by_id,
        )
        for failure_id, group in group_by_failure(merged.corruption_candidates)
    ]

    judge_verdicts: list[JudgeVerdict] | None = None
    if deep and merged.corruption_candidates:
        judge_verdicts = _run_judge(
            merged.corruption_candidates, judge_provider, judge_base_url, judge_model, judge_key_env,
            events_by_id=events_by_id,
        )

    if json_output:
        report = render_json(
            merged,
            judge_verdicts,
            lost_requirements,
            engine_version=_engine_version(),
            config={"parsing": {"skipped": parse_result.skipped, "warnings": parse_result.warnings}},
        )
        text = report.model_dump_json(indent=2)
    else:
        text = render_terminal(merged, judge_verdicts, lost_requirements)

    if output is not None:
        output.write_text(text, encoding="utf-8")
    else:
        typer.echo(text)


def _build_judge_client(
    provider: str, base_url: str | None, model: str | None, key_env: str | None,
) -> tuple[JudgeClient, str]:
    """Resolves a --judge-provider choice into a concrete client + the model
    name actually used. Imports are lazy per-branch (mirrors each client
    module's own lazy SDK import), so choosing one provider never pulls in
    another provider's HTTP stack, and the default (non---deep) analysis
    path never imports any of them (spec 4.8). Constructor calls below are
    positional on purpose -- this module's own keyword-argument names stay
    "key_env" throughout (an env var NAME, never a key value), never the
    other, key-value-shaped identifier some client constructors use, so
    the 4th-secret-leak-vector structural test stays meaningful without a
    growing list of carve-outs."""
    if provider == "nvidia":
        from perpetrator.deep.nvidia import DEFAULT_KEY_ENV, DEFAULT_MODEL, NvidiaJudgeClient

        nvidia_model = model or DEFAULT_MODEL
        return NvidiaJudgeClient(nvidia_model, key_env or DEFAULT_KEY_ENV), nvidia_model

    if provider == "anthropic":
        if not model:
            raise typer.BadParameter(
                "--judge-model is required for --judge-provider anthropic (no validated default)"
            )
        if base_url:
            # Silently ignoring it would let a user believe their proxy was
            # in use while every request went to api.anthropic.com.
            raise typer.BadParameter(
                "--judge-base-url is not supported with --judge-provider anthropic: the Anthropic API is not "
                "OpenAI-wire-compatible. For a proxy, use --judge-provider <name> --judge-base-url <url> instead."
            )
        from perpetrator.deep.anthropic import AnthropicJudgeClient

        return AnthropicJudgeClient(model, key_env or "ANTHROPIC_API_KEY"), model

    preset = _OPENAI_PRESET if provider == "openai" else {}
    custom_base_url = base_url or preset.get("base_url")
    custom_model = model or preset.get("model")
    custom_env = key_env or preset.get("key_env")
    if not custom_base_url:
        raise typer.BadParameter(
            f"unknown --judge-provider '{provider}' -- pass --judge-base-url for a custom OpenAI-compatible endpoint"
        )
    if not custom_env:
        raise typer.BadParameter("--judge-key-env is required when using a custom --judge-base-url")
    if not custom_model:
        # Same rule the anthropic branch already enforced: never invent a
        # model for a provider nothing has been validated against. Without
        # this, model=None went out over the wire.
        raise typer.BadParameter("--judge-model is required when using a custom --judge-base-url")

    from perpetrator.deep.openai_compat import OpenAICompatJudgeClient

    return OpenAICompatJudgeClient(custom_base_url, custom_model, custom_env), custom_model


# Bound applied to the failing event's own output text before it enters the
# judge prompt ONLY. Matches context_corruption.py's lost_content truncation
# (detectors/context_corruption.py:184) -- the judge compares the MEANING of
# lost content against what the failure was about (deep/prompt.py), so both
# sides of that comparison are bounded alike rather than one dwarfing the
# other. This is prompt-token symmetry, not a property of the failure text
# itself: trace_lost_requirements (the deterministic tracer) is a local,
# offline, no-LLM computation with no token budget to respect, so it is
# given _full_failure_text's UNTRUNCATED result instead. Measured (final
# review, week2-run-8-expense.json failure group 15452b88a8c7c90f, failure
# text 2565 chars): truncating the tracer's input the same way silently
# dropped 3 identifiers the failure text genuinely names
# (get_exchange_rate, test_exchange, test_exchange.py) past char 2000.
FAILURE_TEXT_MAX_CHARS = 2000


def _full_failure_text(
    failure_id: str | None,
    group: list[RootCauseHypothesis],
    events_by_id: dict[str, Event] | None = None,
) -> str:
    """The failing event's own output describes the failure -- true for any
    framework, not just this corpus (measured: on
    week2-fix-4-wordcount-inject.json the failing event's output already
    holds a rich error_summary/report; task-failuretext-brief.md). Read off
    `events_by_id` (built by `analyze` from the trace it already parsed --
    never re-parsed, never a global) rather than D2's Evidence. Returned
    UNTRUNCATED -- callers that need a bounded version (the judge prompt;
    see FAILURE_TEXT_MAX_CHARS) truncate on top of this, this function never
    does, so the one deterministic, no-LLM consumer (trace_lost_requirements)
    can read the whole thing.

    Falls back to D2's status/outcome Evidence quote -- today's only
    generically-available description -- when no lookup was given, the
    failure event id isn't in it, or its output text is empty. That quote is
    thin (the literal `status=X outcome=Y`) but honest: it is the one thing
    every D2 candidate carries, on any trace, so it remains the answer for a
    failure event this function cannot read text from.

    Operates on ONE group already partitioned by failure_event_id_of
    (detectors/candidates.py:group_by_failure) -- failure_id is that group's
    key, group its candidates. The fallback's Evidence lookup deliberately
    reads the entry whose event_id matches failure_id, NOT chain[-1]:
    merge_hypotheses concatenates the chains of a merged group
    (detectors/merge.py), so a merged candidate's last chain element is
    whatever its last component happened to contribute -- routinely not a
    failure event at all. Evidence survives merge as a deduped set, so every
    component's failure entry is still readable here regardless.

    Grouping by failure (Task 1) means two distinct failures never reach
    this function together -- each call sees only the group that shares
    failure_id, so there is nothing left to refuse."""
    if failure_id is None:
        # No D2 candidate can reach here (context_corruption.py always cites
        # the failure), so this covers only a future third-party detector
        # whose candidates omit it -- say so rather than invent a failure.
        return "No candidate carries a failure Evidence entry describing the downstream failure."

    if events_by_id is not None:
        failing_event = events_by_id.get(failure_id)
        if failing_event is not None:
            text = failing_event.outputs.flat_text()
            if text:
                return text

    for c in group:
        for e in c.evidence:
            if e.field in FAILURE_EVIDENCE_FIELDS and e.event_id == failure_id:
                return e.quote or f"Event {failure_id} reached a failure state."
    return f"Event {failure_id} reached a failure state."


def _generic_failure_description(
    failure_id: str | None,
    group: list[RootCauseHypothesis],
    events_by_id: dict[str, Event] | None = None,
) -> str:
    """The judge-prompt-bound view of _full_failure_text: truncated to
    FAILURE_TEXT_MAX_CHARS for prompt symmetry with lost_content (see that
    constant's comment). Use _full_failure_text directly for any consumer
    that is not a judge prompt -- trace_lost_requirements in particular must
    never go through this truncated wrapper."""
    return _full_failure_text(failure_id, group, events_by_id)[:FAILURE_TEXT_MAX_CHARS]


def _run_judge(
    candidates: list[RootCauseHypothesis],
    provider: str,
    base_url: str | None,
    model: str | None,
    key_env: str | None,
    events_by_id: dict[str, Event] | None = None,
) -> list[JudgeVerdict]:
    """Judges each D2 failure group independently (Task 2). Measured over the
    project's corpus: the old one-description-per-run refusal fired on 10 of
    10 traces that produce candidates -- --deep was executable on exactly one
    synthetic demo fixture. Grouping first (group_by_failure) removes the
    refusal entirely instead of loosening it.

    events_by_id resolves each group's failure_id to its Event, so
    _generic_failure_description can read the failing event's own output
    text instead of D2's content-free status=/outcome= Evidence quote
    (task-failuretext-brief.md). `analyze` always passes it (built from the
    events it already parsed). Defaults to None so an existing caller with no
    Event lookup at hand -- datasets/noob-corpus-v1/measure_judge_top1.py,
    out of this task's scope -- keeps working unmodified, degraded to the
    old status=/outcome= fallback rather than broken.

    The client is built once and a single cache dict is shared across every
    group's judge_candidates call, so two groups that happen to produce an
    identical prompt cost one call, not two -- and JudgeVerdict.cached
    becomes reachable in a real run for the first time (previously cli.py
    never passed a cache at all)."""
    try:
        client, resolved_model = _build_judge_client(provider, base_url, model, key_env)
    except ModuleNotFoundError as exc:
        # Each client lazy-imports its own SDK inside __init__, so a provider
        # whose package isn't installed surfaces here and nowhere else. One
        # chokepoint rather than a try/except per branch.
        missing = exc.name or "the provider's SDK"
        extra = _SDK_EXTRA.get(missing)
        install = f'pip install "perpetrator[{extra}]"' if extra else f"pip install {missing}"
        raise typer.BadParameter(
            f"--judge-provider {provider} requires the '{missing}' package, which is not installed. "
            f"Install it with: {install}"
        ) from exc
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc

    # Imported here, not at module level: perpetrator.deep must stay off the
    # default analysis path entirely (spec 4.8, deep/__init__.py's invariant).
    from perpetrator.deep.judge import judge_candidates

    cache: dict[str, str] = {}
    return [
        judge_candidates(
            group,
            _generic_failure_description(failure_id, group, events_by_id),
            client,
            cache=cache,
            model=resolved_model,
        )
        for failure_id, group in group_by_failure(candidates)
    ]


def main() -> None:
    # Report text contains non-ASCII: the caveat lines are prefixed with the
    # warning glyph U+26A0. (Report strings were Cyrillic when this was first
    # hit; 5797c33 translated them, but the glyph alone still triggers it.)
    # Real Windows terminals can default stdout to a narrow codepage
    # (e.g. cp1251) that can't encode it -- reproduced
    # directly via the installed `perp` executable, not hypothetical.
    # CliRunner-based tests never hit this (they capture through an
    # in-memory buffer, not a real console), so this must be fixed here,
    # at the actual process entry point, not just in test/gate scripts.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    app()
