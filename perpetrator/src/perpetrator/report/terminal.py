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
from perpetrator.detectors.candidates import lost_content_of
from perpetrator.models import JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses, redact_verdict
from perpetrator.report.pairing import CandidateWithVerdict, pair_candidates

_JUDGE_CAVEAT = "Semantic judgment by the LLM judge, not a deterministic fact."
_NO_DEEP_HINT = "--deep not run. Run --deep for causal analysis."
_UNRANKED_HINT = "--deep ran, but did not evaluate this specific candidate."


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
        lines.append(f"judge rank {pair.judged.rank}, relevance {pair.judged.semantic_relevance:.2f}:")
        lines.append(pair.judged.reasoning)
        lines.append(f"⚠ {_JUDGE_CAVEAT}")
    elif verdict_present:
        lines.append(f"⚠ {_UNRANKED_HINT}")
    else:
        lines.append(f"⚠ {_NO_DEEP_HINT}")
    return Panel("\n".join(lines), title="[CANDIDATE] context_corruption")


def render_terminal(merge_result: MergeResult, judge_verdict: JudgeVerdict | None = None) -> str:
    loop_findings = redact_hypotheses(merge_result.loop_findings)
    corruption_candidates = redact_hypotheses(merge_result.corruption_candidates)
    redacted_verdict = redact_verdict(judge_verdict) if judge_verdict is not None else None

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
        if redacted_verdict is not None:
            decisive_note = "decisive" if redacted_verdict.decisive else (
                f"not decisive: {redacted_verdict.abstention_reason}"
            )
            console.print(f"Judge verdict for this run: {decisive_note}")
        pairs = pair_candidates(corruption_candidates, redacted_verdict)
        for pair in pairs:
            console.print(_render_corruption_candidate(pair, verdict_present=redacted_verdict is not None))

    return console.export_text()
