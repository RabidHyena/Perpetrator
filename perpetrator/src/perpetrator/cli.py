"""perp analyze: the one command wrapping the full pipeline (spec 4.7).
Core only -- --deep, --json, --output. No --config (calibrated thresholds
stay internal until a real external-tuning need exists), no verbosity
(that's Reporter's job, not a CLI flag)."""
from __future__ import annotations

import sys
from importlib.metadata import version
from pathlib import Path
from typing import Literal

import typer

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.deep.judge import JudgeClient, judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.models import Event, JudgeVerdict, RootCauseHypothesis
from perpetrator.report.json_report import render_json
from perpetrator.report.terminal import render_terminal

app = typer.Typer()


@app.callback()
def _callback() -> None:
    """perp: causal-graph analysis for multi-agent LLM traces.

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
    deep: bool = typer.Option(
        False, "--deep", help="Run the --deep LLM judge (requires NVIDIA_API_KEY in the environment)"
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit the machine-readable JSON report instead of the terminal report"
    ),
    output: Path | None = typer.Option(
        None, "--output", help="Write the report to this file instead of stdout"
    ),
) -> None:
    parse_result = parse_trace_file(trace)
    events = parse_result.events
    events = apply_outcome_policy(events, _combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))

    judge_verdict: JudgeVerdict | None = None
    if deep and merged.corruption_candidates:
        judge_verdict = _run_judge(merged.corruption_candidates)

    if json_output:
        report = render_json(
            merged,
            judge_verdict,
            engine_version=_engine_version(),
            config={"parsing": {"skipped": parse_result.skipped, "warnings": parse_result.warnings}},
        )
        text = report.model_dump_json(indent=2)
    else:
        text = render_terminal(merged, judge_verdict)

    if output is not None:
        output.write_text(text, encoding="utf-8")
    else:
        typer.echo(text)


def _build_judge_client() -> JudgeClient:
    from perpetrator.deep.nvidia import NvidiaJudgeClient  # lazy: mirrors NvidiaJudgeClient's
    # own lazy openai import, keeps the default (non---deep) analysis path
    # free of an HTTP stack import (spec 4.8).

    return NvidiaJudgeClient()


def _generic_failure_description(candidates: list[RootCauseHypothesis]) -> str:
    """The only failure-description source generically available for an
    arbitrary trace: D2 always attaches a status/outcome Evidence entry to
    the failure event each candidate reaches (context_corruption.py).
    Thinner than a bespoke checker's free-text explanation, but honest --
    it's the only thing every D2 candidate carries, on any trace."""
    failure_ids = {c.chain[-1] for c in candidates}
    if len(failure_ids) > 1:
        raise typer.BadParameter(
            f"--deep currently supports one shared downstream failure per run; "
            f"found {len(failure_ids)} distinct failures among the corruption candidates. "
            "This trace shape is untested -- rerun without --deep."
        )
    failure_id = next(iter(failure_ids))
    for c in candidates:
        for e in c.evidence:
            if e.event_id == failure_id and e.field in ("status", "outcome"):
                return e.quote
    return f"Event {failure_id} reached a failure state."


def _run_judge(candidates: list[RootCauseHypothesis]) -> JudgeVerdict:
    failure_description = _generic_failure_description(candidates)
    try:
        client = _build_judge_client()
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    return judge_candidates(candidates, failure_description, client)


def main() -> None:
    # Report text can contain non-ASCII (Cyrillic caveats, the warning
    # glyph U+26A0). Real Windows terminals can default stdout to a
    # narrow codepage (e.g. cp1251) that can't encode either -- reproduced
    # directly via the installed `perp` executable, not hypothetical.
    # CliRunner-based tests never hit this (they capture through an
    # in-memory buffer, not a real console), so this must be fixed here,
    # at the actual process entry point, not just in test/gate scripts.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    app()
