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
from perpetrator.detectors.lost_requirements import LostRequirement
from perpetrator.models import JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.boundary import (
    redact_hypotheses,
    redact_lost_requirements,
    redact_report_config,
    redact_verdict,
)
from perpetrator.report.pairing import (
    CandidateWithVerdict,
    align_lost_requirements_with_groups,
    align_verdicts_with_groups,
    pair_candidates,
)

REPORT_SCHEMA_VERSION = 3


class CorruptionCandidateReport(BaseModel):
    candidate: RootCauseHypothesis
    judged: JudgedCandidate | None = None


class JudgeGroupReport(BaseModel):
    """One --deep verdict per D2 failure group (spec 3.3, Task 2). No
    failure description here -- only the failure_event_id, a trace-derived
    identifier, not free text lifted from trace content (redact/boundary.py
    guards RootCauseHypothesis/JudgeVerdict; a description would route
    around it).

    experimental is always True: every entry here exists only because the
    LLM judge ran and produced a verdict for that group (Task 2's judge
    demotion) -- there is no other way for a JudgeGroupReport to exist."""

    failure_event_id: str | None
    decisive: bool
    abstention_reason: str | None
    model: str | None
    experimental: bool = True


class LostRequirementReport(BaseModel):
    """Mirrors detectors/lost_requirements.py's LostRequirement fields
    exactly -- a dedicated pydantic model, not the dataclass itself
    (same pattern JudgeGroupReport already uses for JudgeVerdict), so the
    JSON schema stays a pydantic-owned contract independent of the
    detector's own internal type."""

    identifier: str
    drop_count: int
    first_drop_candidate_id: str
    first_drop_from_agent: str | None
    first_drop_to_agent: str | None


class FailureLostRequirementsReport(BaseModel):
    """One entry per D2 failure group (Task 2), always present regardless of
    --deep: the tracing pass is deterministic and runs on the default path,
    unlike judge_verdicts which only has entries when the judge actually
    ran. An empty lost_requirements list is a real, honest outcome (the
    failure's own text named no identifiers), not an omitted group."""

    failure_event_id: str | None
    lost_requirements: list[LostRequirementReport] = []


class ReportJSON(BaseModel):
    schema_version: int = REPORT_SCHEMA_VERSION
    loop_findings: list[RootCauseHypothesis]
    corruption_candidates: list[CorruptionCandidateReport]
    lost_requirements: list[FailureLostRequirementsReport] = []
    judge_ran: bool
    judge_verdicts: list[JudgeGroupReport] = []
    engine_version: str | None = None
    config: dict | None = None


def render_json(
    merge_result: MergeResult,
    judge_verdicts: list[JudgeVerdict] | None = None,
    lost_requirements: list[list[LostRequirement]] | None = None,
    *,
    engine_version: str | None = None,
    config: dict | None = None,
) -> ReportJSON:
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
    group_lost_requirements = align_lost_requirements_with_groups(groups, redacted_lost_requirements)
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

    # Unlike group_reports above, this list carries one entry per group
    # UNCONDITIONALLY: tracing runs on the default path regardless of --deep
    # (Task 2), so there is no "judge didn't run" analogue to filter on here.
    lost_requirement_reports = [
        FailureLostRequirementsReport(
            failure_event_id=failure_id,
            lost_requirements=[
                LostRequirementReport(
                    identifier=r.identifier,
                    drop_count=r.drop_count,
                    first_drop_candidate_id=r.first_drop_candidate_id,
                    first_drop_from_agent=r.first_drop_from_agent,
                    first_drop_to_agent=r.first_drop_to_agent,
                )
                for r in reqs
            ],
        )
        for (failure_id, _group), reqs in zip(groups, group_lost_requirements)
    ]

    return ReportJSON(
        loop_findings=loop_findings,
        corruption_candidates=candidate_reports,
        lost_requirements=lost_requirement_reports,
        judge_ran=redacted_verdicts is not None,
        judge_verdicts=group_reports,
        engine_version=engine_version,
        config=redact_report_config(config) if config is not None else None,
    )
