from __future__ import annotations

from perpetrator.models import Evidence, JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.report.pairing import pair_candidates


def _candidate(from_id: str, to_id: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=[from_id, to_id],
        failure_type="context_corruption",
        confidence=0.8,
        narrative=f"Handoff {from_id}->{to_id} lost content.",
        evidence=[Evidence(event_id=from_id, quote="lost fact", field="lost_content")],
        detector="D2",
    )


def test_no_verdict_means_all_unjudged():
    candidates = [_candidate("a", "b"), _candidate("c", "d")]
    result = pair_candidates(candidates, None)
    assert [r.judged for r in result] == [None, None]
    assert [r.candidate for r in result] == candidates


def test_verdict_matches_by_candidate_id():
    candidates = [_candidate("a", "b"), _candidate("c", "d")]
    verdict = JudgeVerdict(
        ranked=[
            JudgedCandidate(candidate_id="a->b", rank=1, semantic_relevance=0.95, reasoning="matches"),
        ],
        decisive=True,
    )
    result = pair_candidates(candidates, verdict)
    assert result[0].judged is not None
    assert result[0].judged.reasoning == "matches"
    assert result[1].judged is None  # ran, but this one wasn't ranked -- state 3


def test_empty_candidates_list():
    assert pair_candidates([], None) == []
    verdict = JudgeVerdict(ranked=[], decisive=False, abstention_reason="no candidates")
    assert pair_candidates([], verdict) == []
