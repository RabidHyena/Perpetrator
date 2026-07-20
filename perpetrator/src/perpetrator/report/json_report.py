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
from perpetrator.models import JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses, redact_report_config, redact_verdict
from perpetrator.report.pairing import pair_candidates

REPORT_SCHEMA_VERSION = 1


class CorruptionCandidateReport(BaseModel):
    candidate: RootCauseHypothesis
    judged: JudgedCandidate | None = None


class ReportJSON(BaseModel):
    schema_version: int = REPORT_SCHEMA_VERSION
    loop_findings: list[RootCauseHypothesis]
    corruption_candidates: list[CorruptionCandidateReport]
    judge_ran: bool
    judge_decisive: bool | None = None
    judge_abstention_reason: str | None = None
    judge_model: str | None = None
    engine_version: str | None = None
    config: dict | None = None


def render_json(
    merge_result: MergeResult,
    judge_verdict: JudgeVerdict | None = None,
    *,
    engine_version: str | None = None,
    config: dict | None = None,
) -> ReportJSON:
    loop_findings = redact_hypotheses(merge_result.loop_findings)
    corruption_candidates = redact_hypotheses(merge_result.corruption_candidates)
    redacted_verdict = redact_verdict(judge_verdict) if judge_verdict is not None else None

    pairs = pair_candidates(corruption_candidates, redacted_verdict)
    candidate_reports = [
        CorruptionCandidateReport(candidate=p.candidate, judged=p.judged) for p in pairs
    ]

    return ReportJSON(
        loop_findings=loop_findings,
        corruption_candidates=candidate_reports,
        judge_ran=redacted_verdict is not None,
        judge_decisive=redacted_verdict.decisive if redacted_verdict is not None else None,
        judge_abstention_reason=redacted_verdict.abstention_reason if redacted_verdict is not None else None,
        judge_model=redacted_verdict.model if redacted_verdict is not None else None,
        engine_version=engine_version,
        config=redact_report_config(config) if config is not None else None,
    )
