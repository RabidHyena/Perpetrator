"""Matches D2 corruption candidates to their --deep judge verdict entry, if
any. Shared by terminal.py and json_report.py so this matching logic exists
exactly once."""
from __future__ import annotations

from dataclasses import dataclass

from perpetrator.detectors.candidates import candidate_id
from perpetrator.models import JudgedCandidate, JudgeVerdict, RootCauseHypothesis


def align_verdicts_with_groups(
    groups: list[tuple[str | None, list[RootCauseHypothesis]]],
    verdicts: list[JudgeVerdict] | None,
) -> list[JudgeVerdict | None]:
    """One verdict per group_by_failure group, aligned 1:1 by position --
    cli.py's _run_judge builds `verdicts` from this exact group_by_failure
    order, so verdicts[i] is always group[i]'s own verdict. verdicts=None
    means --deep never ran: every group gets None.

    A length mismatch used to fail two different ways depending on the
    caller: terminal.py indexed straight into the list and raised a bare
    IndexError; json_report.py used zip(), which silently drops the
    trailing group instead while judge_ran stayed True -- a report that
    quietly omits a failure group. Both renderers now call this and get
    the same loud failure instead."""
    if verdicts is None:
        return [None] * len(groups)
    if len(verdicts) != len(groups):
        raise ValueError(
            f"judge_verdicts has {len(verdicts)} entries but there are {len(groups)} "
            "failure groups from group_by_failure; verdicts must align 1:1 with groups"
        )
    return verdicts


@dataclass
class CandidateWithVerdict:
    candidate: RootCauseHypothesis
    judged: JudgedCandidate | None


def pair_candidates(
    candidates: list[RootCauseHypothesis], verdicts: list[JudgeVerdict] | None
) -> list[CandidateWithVerdict]:
    """verdicts=None means --deep was never run (every candidate unjudged).
    verdicts not None but a candidate's id absent from every verdict's
    .ranked means the judge ran but did not rank that specific candidate --
    callers must not conflate the two; they check `verdicts is None`
    separately from `.judged is None` to tell them apart.

    verdicts holds one JudgeVerdict per failure group (cli.py's _run_judge
    builds it from group_by_failure order). Candidate ids are unique per
    candidate, so verdicts from different groups cannot collide; if the same
    id somehow appears twice across verdicts, the first one wins."""
    if verdicts is None:
        return [CandidateWithVerdict(candidate=c, judged=None) for c in candidates]

    by_id: dict[str, JudgedCandidate] = {}
    for verdict in verdicts:
        for jc in verdict.ranked:
            by_id.setdefault(jc.candidate_id, jc)

    return [
        CandidateWithVerdict(candidate=c, judged=by_id.get(candidate_id(c)))
        for c in candidates
    ]
