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
    result = pair_candidates(candidates, [verdict])
    assert result[0].judged is not None
    assert result[0].judged.reasoning == "matches"
    assert result[1].judged is None  # ran, but this one wasn't ranked -- state 3


def test_empty_candidates_list():
    assert pair_candidates([], None) == []
    verdict = JudgeVerdict(ranked=[], decisive=False, abstention_reason="no candidates")
    assert pair_candidates([], [verdict]) == []


def test_two_verdicts_pair_candidates_from_both_groups():
    candidates = [_candidate("a", "b"), _candidate("c", "d")]
    verdict_1 = JudgeVerdict(
        ranked=[JudgedCandidate(candidate_id="a->b", rank=1, semantic_relevance=0.9, reasoning="group 1")],
        decisive=True,
    )
    verdict_2 = JudgeVerdict(
        ranked=[JudgedCandidate(candidate_id="c->d", rank=1, semantic_relevance=0.8, reasoning="group 2")],
        decisive=True,
    )
    result = pair_candidates(candidates, [verdict_1, verdict_2])
    assert result[0].judged is not None and result[0].judged.reasoning == "group 1"
    assert result[1].judged is not None and result[1].judged.reasoning == "group 2"


def test_duplicate_candidate_id_across_verdicts_first_one_wins():
    candidates = [_candidate("a", "b")]
    verdict_1 = JudgeVerdict(
        ranked=[JudgedCandidate(candidate_id="a->b", rank=1, semantic_relevance=0.9, reasoning="first")],
        decisive=True,
    )
    verdict_2 = JudgeVerdict(
        ranked=[JudgedCandidate(candidate_id="a->b", rank=1, semantic_relevance=0.1, reasoning="second")],
        decisive=True,
    )
    result = pair_candidates(candidates, [verdict_1, verdict_2])
    assert result[0].judged.reasoning == "first"
