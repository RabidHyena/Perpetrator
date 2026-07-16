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
    assert len(merged.loop_findings) == 1
    assert len(merged.corruption_candidates) == 1


def test_overlapping_hypotheses_merge_and_keep_both_failure_types():
    # spec 4.6's canonical case: a loop that contains a corruption. The
    # merged group carries BOTH components, so it must appear in BOTH
    # outputs -- loop_findings (ranked) AND corruption_candidates
    # (unranked) -- not just one. A mutually-exclusive split would let the
    # corruption component be silently swallowed into loop_findings,
    # making it invisible as a candidate: exactly the hidden-candidate bug
    # this whole split exists to prevent.
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert len(merged.loop_findings) == 1
    assert len(merged.corruption_candidates) == 1
    assert merged.loop_findings[0] is merged.corruption_candidates[0]
    assert set(merged.loop_findings[0].failure_type.split("+")) == {"loop", "context_corruption"}


def test_mixed_group_corruption_component_is_not_swallowed_by_loop_findings():
    # Same scenario as above, phrased as the specific regression this
    # guards: corruption_candidates must not come back empty just because
    # every hypothesis in this run happens to also carry a loop component.
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert merged.corruption_candidates != [], (
        "the corruption candidate must remain visible even though it merged "
        "with a loop hypothesis -- it must not disappear into loop_findings"
    )


def test_merged_confidence_is_the_max_of_the_group():
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert merged.loop_findings[0].confidence == 0.8


def test_loop_findings_are_ranked_by_confidence_descending():
    a = _hyp(["e1"], "loop", 0.3, "loop")
    b = _hyp(["e2"], "loop", 0.9, "loop")
    merged = merge_hypotheses([a, b])
    assert [h.confidence for h in merged.loop_findings] == [0.9, 0.3]


def test_corruption_candidates_are_an_unranked_set_not_merged_into_loop_ranking():
    # D2's confidence is not a validated causal ranking (spec 4.5, Task 10 --
    # five discriminators tried and falsified), so a higher-confidence
    # corruption candidate must NOT be sorted above, or interleaved with,
    # loop_findings the way the old single-pile confidence-descending sort
    # used to do.
    a = _hyp(["e1"], "loop", 0.3, "loop")
    b = _hyp(["e9"], "context_corruption", 0.9, "context_corruption")
    merged = merge_hypotheses([a, b])
    assert merged.loop_findings == [a]
    assert merged.corruption_candidates == [b]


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
    assert len(merged.loop_findings) == 1
    assert merged.loop_findings[0].evidence == [shared]
