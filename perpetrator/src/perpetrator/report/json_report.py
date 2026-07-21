"""Versioned, stable JSON report (spec 4.7/5.2). Mirrors MergeResult's
loop_findings/corruption_candidates split exactly -- a programmatic
consumer gets the same D1-fact-vs-D2-candidate separation the terminal
renderer shows visually. engine_version/config are accepted as optional
metadata the caller supplies; Reporter itself has no access to
process-level version/config state, so `perp analyze` passes both in
(see cli.py's render_json call)."""
from __future__ import annotations

from pydantic import BaseModel

from perpetrator.detectors import MergeResult
from perpetrator.detectors.candidates import group_by_failure
from perpetrator.models import JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses, redact_report_config, redact_verdict
from perpetrator.report.pairing import CandidateWithVerdict, align_verdicts_with_groups, pair_candidates

REPORT_SCHEMA_VERSION = 2


class CorruptionCandidateReport(BaseModel):
    candidate: RootCauseHypothesis
    judged: JudgedCandidate | None = None


class JudgeGroupReport(BaseModel):
    """One --deep verdict per D2 failure group (spec 3.3, Task 2). No
    failure description here -- only the failure_event_id, a trace-derived
    identifier, not free text lifted from trace content (redact/boundary.py
    guards RootCauseHypothesis/JudgeVerdict; a description would route
    around it)."""

    failure_event_id: str | None
    decisive: bool
    abstention_reason: str | None
    model: str | None


class ReportJSON(BaseModel):
    schema_version: int = REPORT_SCHEMA_VERSION
    loop_findings: list[RootCauseHypothesis]
    corruption_candidates: list[CorruptionCandidateReport]
    judge_ran: bool
    judge_verdicts: list[JudgeGroupReport] = []
    engine_version: str | None = None
    config: dict | None = None


def render_json(
    merge_result: MergeResult,
    judge_verdicts: list[JudgeVerdict] | None = None,
    *,
    engine_version: str | None = None,
    config: dict | None = None,
) -> ReportJSON:
    loop_findings = redact_hypotheses(merge_result.loop_findings)
    corruption_candidates = redact_hypotheses(merge_result.corruption_candidates)
    redacted_verdicts = (
        [redact_verdict(v) for v in judge_verdicts] if judge_verdicts is not None else None
    )

    # Paired per group, not over the flat candidate list against every
    # verdict merged together: verdicts[i] is documented (cli.py's
    # _run_judge) to be group[i]'s own verdict only, and terminal.py already
    # reads it that way. A verdict whose .ranked names a candidate_id from a
    # DIFFERENT group is a judge error, not something to honour -- pairing
    # per group is what makes both renderers agree on the same input.
    #
    # Concatenating each group's pairs (rather than collecting them into an
    # id-keyed dict first) matters: two candidates that were not merged
    # (merge_hypotheses' Jaccard threshold keeps them separate) can still
    # share the same chain[0]->chain[1] handoff while reaching different
    # failures, so an id-keyed dict would collapse them and let the last
    # group processed overwrite an earlier group's judged entry.
    groups = group_by_failure(corruption_candidates)
    group_verdicts = align_verdicts_with_groups(groups, redacted_verdicts)
    all_pairs: list[CandidateWithVerdict] = [
        pair
        for (_failure_id, group), verdict in zip(groups, group_verdicts)
        for pair in pair_candidates(group, [verdict] if verdict is not None else None)
    ]
    candidate_reports = [
        CorruptionCandidateReport(candidate=pair.candidate, judged=pair.judged) for pair in all_pairs
    ]

    # The failure_event_id per group comes from the candidates (group_by_failure),
    # never from the verdict -- JudgeVerdict carries no failure field.
    group_reports = [
        JudgeGroupReport(
            failure_event_id=failure_id,
            decisive=verdict.decisive,
            abstention_reason=verdict.abstention_reason,
            model=verdict.model,
        )
        for (failure_id, _group), verdict in zip(groups, group_verdicts)
        if verdict is not None
    ]

    return ReportJSON(
        loop_findings=loop_findings,
        corruption_candidates=candidate_reports,
        judge_ran=redacted_verdicts is not None,
        judge_verdicts=group_reports,
        engine_version=engine_version,
        config=redact_report_config(config) if config is not None else None,
    )
