"""Terminal report renderer (spec 4.7). Pure function: builds a
rich.console.Console(record=True) and returns its plain-text export --
no printing to a live console, no file I/O. D1 (loop_findings) is rendered
as a deterministic fact; D2 (corruption_candidates) is always rendered as
a candidate with an explicit epistemic caveat, whether or not --deep ran --
this split is spec 4.6's finding restated at the presentation layer, not a
formatting choice."""
from __future__ import annotations

import io

from rich.console import Console
from rich.panel import Panel

from perpetrator.detectors import MergeResult
from perpetrator.detectors.candidates import group_by_failure, lost_content_of
from perpetrator.detectors.lost_requirements import LostRequirement
from perpetrator.models import JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses, redact_lost_requirements, redact_verdict
from perpetrator.report.pairing import (
    CandidateWithVerdict,
    align_lost_requirements_with_groups,
    align_verdicts_with_groups,
    pair_candidates,
)

_JUDGE_CAVEAT = "Semantic judgment by the LLM judge, not a deterministic fact."
# Judge demotion (Task 2): a neutral note, not an urging one -- --deep is an
# optional extra, not something every report is incomplete without.
_NO_DEEP_HINT = "--deep (optional LLM ranking) was not run."
_UNRANKED_HINT = "--deep ran, but did not evaluate this specific candidate."
_EXPERIMENTAL_JUDGE_MARKER = "[EXPERIMENTAL]"
_NO_IDENTIFIERS_LINE = "Failure text names no identifiers to trace."


def _render_loop_finding(h: RootCauseHypothesis) -> Panel:
    is_pure_loop = "context_corruption" not in h.failure_type.split("+")
    title = f"[DETERMINISTIC] {h.failure_type}" if is_pure_loop else f"[MIXED] {h.failure_type}"
    lines = [h.narrative, f"chain: {' -> '.join(h.chain)}", f"confidence: {h.confidence:.2f}"]
    for e in h.evidence:
        lines.append(f"evidence [{e.field}] @ {e.event_id}: {e.quote}")
    if not is_pure_loop:
        lines.append(f"⚠ {_JUDGE_CAVEAT}")
    return Panel("\n".join(lines), title=title)


def _render_corruption_candidate(pair: CandidateWithVerdict, verdict_present: bool) -> Panel:
    c = pair.candidate
    lines = [
        # chain[1], not chain[-1]: D2 builds chain = [source] + path(recipient
        # -> failure) (context_corruption.py), so the recipient is the SECOND
        # element and the last one is the downstream failure -- a different
        # event entirely on any chain longer than two (all 23 candidates on
        # week2-run-10-jobqueue.json, chains 10-15 long). Same two elements
        # detectors/candidates.py:candidate_id keys the judge's verdict on, so
        # what is printed and what is paired cannot describe different hops.
        f"handoff: {c.chain[0]} -> {c.chain[1]}",
        f"lost content: {lost_content_of(c)}",
        f"confidence: {c.confidence:.2f}",
    ]
    if pair.judged is not None:
        lines.append(
            f"{_EXPERIMENTAL_JUDGE_MARKER} judge rank {pair.judged.rank}, "
            f"relevance {pair.judged.semantic_relevance:.2f}:"
        )
        lines.append(pair.judged.reasoning)
        lines.append(f"⚠ {_JUDGE_CAVEAT}")
    elif verdict_present:
        lines.append(f"⚠ {_UNRANKED_HINT}")
    else:
        lines.append(f"⚠ {_NO_DEEP_HINT}")
    return Panel("\n".join(lines), title="[CANDIDATE] context_corruption")


def _decisive_note(verdict: JudgeVerdict) -> str:
    return "decisive" if verdict.decisive else f"not decisive: {verdict.abstention_reason}"


def _failure_group_label(failure_id: str | None) -> str:
    """group_by_failure's key: a failure event id, or None when a candidate
    carries no failure Evidence at all (a hypothetical third-party
    detector's output -- context_corruption.py always attaches one, see
    detectors/candidates.py:failure_event_id_of). Render that honestly
    instead of the Python literal "None"."""
    return failure_id if failure_id is not None else "(no identified failure event)"


def _candidate_count(count: int) -> str:
    return f"{count} candidate" if count == 1 else f"{count} candidates"


def _agent_label(agent: str | None) -> str:
    """An unresolvable source/target event (trace_lost_requirements.py's
    unknown-event-id case) must render honestly, not silently as the
    Python literal "None"."""
    return agent if agent is not None else "(unknown)"


def _lost_requirements_block(requirements: list[LostRequirement]) -> str:
    """Task 2's deterministic tracing section, rendered per failure group
    BEFORE the candidate panels: one row per traced requirement, or one
    honest line when the failure's own text named no identifiers at all
    (empty result is a real, common outcome -- not a bug to hide)."""
    lines = ["Lost requirements (deterministic)"]
    if not requirements:
        lines.append(f"  {_NO_IDENTIFIERS_LINE}")
    else:
        for r in requirements:
            # {identifier:<20} PADS a short identifier out to column 20 but
            # adds nothing once the identifier is already >=20 chars (e.g. a
            # redacted one, "[REDACTED:nvidia_key]" is 21) -- the literal
            # space after the field, not the field's own padding, is what
            # guarantees a separator from "dropped..." regardless of length.
            lines.append(
                f"  {r.identifier:<20} dropped on {r.drop_count} handoff(s); "
                f"first at {_agent_label(r.first_drop_from_agent)} -> {_agent_label(r.first_drop_to_agent)}"
            )
    return "\n".join(lines)


def render_terminal(
    merge_result: MergeResult,
    judge_verdicts: list[JudgeVerdict] | None = None,
    lost_requirements: list[list[LostRequirement]] | None = None,
) -> str:
    loop_findings = redact_hypotheses(merge_result.loop_findings)
    corruption_candidates = redact_hypotheses(merge_result.corruption_candidates)
    redacted_verdicts = (
        [redact_verdict(v) for v in judge_verdicts] if judge_verdicts is not None else None
    )
    redacted_lost_requirements = (
        [redact_lost_requirements(reqs) for reqs in lost_requirements]
        if lost_requirements is not None
        else None
    )

    # file=io.StringIO(): render_terminal is a pure function, it must never
    # write to a real, live console (which on legacy Windows terminals can
    # fail to encode characters like the caveat's warning glyph, U+26A0,
    # depending on the active codepage). record=True + export_text() below
    # is the only output path.
    console = Console(record=True, width=100, file=io.StringIO())

    if not loop_findings and not corruption_candidates:
        console.print("No problems found.")
        return console.export_text()

    if loop_findings:
        console.print("[bold]Loop findings (ranked, deterministic)[/bold]")
        for h in loop_findings:
            console.print(_render_loop_finding(h))

    if corruption_candidates:
        console.print("[bold]Corruption candidates (unranked set)[/bold]")
        # One section per failure group (Task 2), in group_by_failure order.
        # The single-group case must render byte-identically to before this
        # change: heading, the run-level verdict line, then the candidate
        # panels -- no group header. cli.py's _run_judge builds judge_verdicts
        # from this exact same group_by_failure(candidates) call, in the same
        # order, so verdicts[i] is always group[i]'s own verdict.
        groups = group_by_failure(corruption_candidates)
        group_verdicts = align_verdicts_with_groups(groups, redacted_verdicts)
        group_lost_requirements = align_lost_requirements_with_groups(groups, redacted_lost_requirements)
        multi_group = len(groups) > 1
        for index, (failure_id, group) in enumerate(groups):
            verdict = group_verdicts[index]
            if multi_group:
                label = f"Failure {_failure_group_label(failure_id)} ({_candidate_count(len(group))})"
                if verdict is not None:
                    console.print(f"{_EXPERIMENTAL_JUDGE_MARKER} {label} -- judge verdict: {_decisive_note(verdict)}")
                else:
                    console.print(label)
            elif verdict is not None:
                console.print(f"{_EXPERIMENTAL_JUDGE_MARKER} Judge verdict for this run: {_decisive_note(verdict)}")

            console.print(_lost_requirements_block(group_lost_requirements[index]))

            pairs = pair_candidates(group, [verdict] if verdict is not None else None)
            for pair in pairs:
                console.print(_render_corruption_candidate(pair, verdict_present=redacted_verdicts is not None))

    return console.export_text()
