"""Matches D2 corruption candidates to their --deep judge verdict entry, if
any. Shared by terminal.py and json_report.py so this matching logic exists
exactly once."""
from __future__ import annotations

from dataclasses import dataclass

from perpetrator.detectors.candidates import candidate_id
from perpetrator.models import JudgedCandidate, JudgeVerdict, RootCauseHypothesis


@dataclass
class CandidateWithVerdict:
    candidate: RootCauseHypothesis
    judged: JudgedCandidate | None


def pair_candidates(
    candidates: list[RootCauseHypothesis], verdict: JudgeVerdict | None
) -> list[CandidateWithVerdict]:
    """verdict=None means --deep was never run (every candidate unjudged).
    verdict not None but a candidate's id absent from verdict.ranked means
    the judge ran but did not rank that specific candidate -- callers must
    not conflate the two; they check `verdict is None` separately from
    `.judged is None` to tell them apart."""
    if verdict is None:
        return [CandidateWithVerdict(candidate=c, judged=None) for c in candidates]

    by_id = {jc.candidate_id: jc for jc in verdict.ranked}
    return [
        CandidateWithVerdict(candidate=c, judged=by_id.get(candidate_id(c)))
        for c in candidates
    ]
