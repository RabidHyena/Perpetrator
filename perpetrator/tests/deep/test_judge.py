import json

from perpetrator.deep.judge import judge_candidates
from perpetrator.models import Evidence, RootCauseHypothesis


class FakeClient:
    def __init__(self, response: str):
        self.response = response
        self.calls = 0

    def complete(self, prompt: str) -> str:
        self.calls += 1
        return self.response


def _candidate(cid: str, lost: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=[f"{cid}_from", f"{cid}_to", "fail"], failure_type="context_corruption",
        confidence=0.5, narrative="n",
        evidence=[Evidence(event_id=f"{cid}_from", quote=lost, field="lost_content")],
        detector="context_corruption",
    )


_DECISIVE = json.dumps({
    "ranked": [{"candidate_id": "c1_from->c1_to", "rank": 1, "semantic_relevance": 0.9, "reasoning": "auth was lost"},
               {"candidate_id": "c2_from->c2_to", "rank": 2, "semantic_relevance": 0.1, "reasoning": "cosmetic"}],
    "decisive": True, "abstention_reason": None,
})

_AMBIGUOUS = json.dumps({
    "ranked": [{"candidate_id": "c1_from->c1_to", "rank": 1, "semantic_relevance": 0.5, "reasoning": "maybe"},
               {"candidate_id": "c2_from->c2_to", "rank": 1, "semantic_relevance": 0.5, "reasoning": "maybe"}],
    "decisive": False, "abstention_reason": "both plausibly explain the failure",
})


def test_judge_returns_a_ranking_and_flags_a_decisive_verdict():
    candidates = [_candidate("c1", "AUTH"), _candidate("c2", "COLOR")]
    verdict = judge_candidates(candidates, "QA failed on missing auth", FakeClient(_DECISIVE))

    assert verdict.decisive is True
    assert verdict.ranked[0].candidate_id == "c1_from->c1_to"
    assert verdict.ranked[0].rank == 1


def test_judge_preserves_an_ambiguous_answer_instead_of_forcing_one_culprit():
    candidates = [_candidate("c1", "A"), _candidate("c2", "B")]
    verdict = judge_candidates(candidates, "QA failed", FakeClient(_AMBIGUOUS))

    assert verdict.decisive is False
    assert verdict.abstention_reason == "both plausibly explain the failure"
    assert len(verdict.ranked) == 2


def test_judge_caches_verdicts_by_payload_hash_and_does_not_call_twice():
    candidates = [_candidate("c1", "AUTH"), _candidate("c2", "COLOR")]
    client = FakeClient(_DECISIVE)
    cache: dict[str, str] = {}

    first = judge_candidates(candidates, "QA failed on missing auth", client, cache=cache)
    second = judge_candidates(candidates, "QA failed on missing auth", client, cache=cache)

    assert client.calls == 1
    assert first.cached is False and second.cached is True
    assert first.ranked[0].candidate_id == second.ranked[0].candidate_id


def test_judge_returns_an_empty_verdict_without_calling_the_client_when_there_are_no_candidates():
    client = FakeClient(_DECISIVE)
    verdict = judge_candidates([], "QA failed", client)
    assert verdict.ranked == []
    assert verdict.decisive is False
    assert client.calls == 0


def test_judge_does_not_crash_on_unparseable_model_output():
    verdict = judge_candidates([_candidate("c1", "A")], "f", FakeClient("I think maybe candidate one?"))
    assert verdict.ranked == []
    assert verdict.decisive is False
    assert verdict.abstention_reason is not None
