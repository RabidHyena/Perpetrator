from perpetrator.models import Evidence, RootCauseHypothesis
from perpetrator.detectors.merge import merge_hypotheses


def _hyp(chain: list[str], failure_type: str, confidence: float, detector: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=chain, failure_type=failure_type, confidence=confidence,
        narrative=f"{failure_type} via {detector}",
        evidence=[Evidence(event_id=chain[0], quote="x", field="inputs")],
        detector=detector,
    )


def test_non_overlapping_hypotheses_both_survive():
    a = _hyp(["e1", "e2"], "loop", 0.5, "loop")
    b = _hyp(["e5", "e6"], "context_corruption", 0.7, "context_corruption")
    merged = merge_hypotheses([a, b])
    assert len(merged) == 2


def test_overlapping_hypotheses_merge_and_keep_both_failure_types():
    # spec 4.6's canonical case: a loop that contains a corruption
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert len(merged) == 1
    assert set(merged[0].failure_type.split("+")) == {"loop", "context_corruption"}


def test_merged_confidence_is_the_max_of_the_group():
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert merged[0].confidence == 0.8


def test_ranked_by_confidence_descending():
    a = _hyp(["e1"], "loop", 0.3, "loop")
    b = _hyp(["e9"], "context_corruption", 0.9, "context_corruption")
    merged = merge_hypotheses([a, b])
    assert [h.confidence for h in merged] == [0.9, 0.3]


def test_merged_evidence_dedupes_identical_entries():
    # Both detectors independently cite the exact same event/quote/field --
    # the merged hypothesis should carry it once, not twice.
    shared = Evidence(event_id="e2", quote="same content", field="outputs")
    a = RootCauseHypothesis(
        chain=["e1", "e2", "e3"], failure_type="loop", confidence=0.4,
        narrative="loop via loop", evidence=[shared], detector="loop",
    )
    b = RootCauseHypothesis(
        chain=["e2", "e3", "e4"], failure_type="context_corruption", confidence=0.8,
        narrative="context_corruption via context_corruption", evidence=[shared], detector="context_corruption",
    )
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert len(merged) == 1
    assert merged[0].evidence == [shared]
