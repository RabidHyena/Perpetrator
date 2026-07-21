from perpetrator.models import Evidence, RootCauseHypothesis
from perpetrator.detectors.candidates import failure_event_id_of, group_by_failure


def _hyp(chain: list[str], evidence: list[Evidence], detector: str = "context_corruption") -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=chain,
        failure_type="context_corruption",
        confidence=0.5,
        narrative="lossy handoff",
        evidence=evidence,
        detector=detector,
    )


def test_failure_event_id_of_reads_status_evidence():
    h = _hyp(
        ["e1", "e2"],
        [Evidence(event_id="e9", quote="failed", field="status")],
    )
    assert failure_event_id_of(h) == "e9"


def test_failure_event_id_of_reads_outcome_evidence():
    h = _hyp(
        ["e1", "e2"],
        [Evidence(event_id="e9", quote="failed", field="outcome")],
    )
    assert failure_event_id_of(h) == "e9"


def test_failure_event_id_of_returns_none_without_failure_evidence():
    h = _hyp(
        ["e1", "e2"],
        [Evidence(event_id="e1", quote="x", field="lost_content")],
    )
    assert failure_event_id_of(h) is None


def test_group_by_failure_partitions_into_two_groups_in_first_appearance_order():
    a = _hyp(["e1", "e2"], [Evidence(event_id="f1", quote="fail 1", field="status")])
    b = _hyp(["e3", "e4"], [Evidence(event_id="f2", quote="fail 2", field="outcome")])
    c = _hyp(["e5", "e6"], [Evidence(event_id="f1", quote="fail 1", field="status")])
    d = _hyp(["e7", "e8"], [Evidence(event_id="f2", quote="fail 2", field="outcome")])

    groups = group_by_failure([a, b, c, d])

    assert [failure_id for failure_id, _ in groups] == ["f1", "f2"]
    assert groups[0][1] == [a, c]
    assert groups[1][1] == [b, d]


def test_group_by_failure_preserves_candidate_order_within_a_group():
    a = _hyp(["e1"], [Evidence(event_id="f1", quote="fail 1", field="status")])
    b = _hyp(["e2"], [Evidence(event_id="f1", quote="fail 1", field="status")])
    c = _hyp(["e3"], [Evidence(event_id="f1", quote="fail 1", field="status")])

    groups = group_by_failure([c, a, b])

    assert groups == [("f1", [c, a, b])]


def test_group_by_failure_collects_none_candidates_into_one_group():
    a = _hyp(["e1"], [Evidence(event_id="e1", quote="x", field="lost_content")])
    b = _hyp(["e2"], [Evidence(event_id="e2", quote="x", field="lost_content")])

    groups = group_by_failure([a, b])

    assert groups == [(None, [a, b])]


def test_group_by_failure_empty_input_returns_empty_list():
    assert group_by_failure([]) == []
