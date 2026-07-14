from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Handoff, LossReport, Payload
from perpetrator.graph.builder import build_graph, path_confidence


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_structural_edge_from_parent_id():
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    graph = build_graph([a, b], [])
    assert graph.graph.has_edge("a", "b")
    assert graph.graph["a"]["b"]["edge_type"] == "structural"
    assert graph.graph["a"]["b"]["confidence"] == 1.0


def test_data_flow_edge_from_handoff_takes_priority_over_temporal():
    a = _event("a", "sa", 0)
    b = _event("b", "architect", 5)
    handoff = Handoff(
        from_event_id="a", to_event_id="b", carried_content="x", mode="text",
        confidence=0.7, loss_report=LossReport(fraction_transferred=1.0),
    )
    graph = build_graph([a, b], [handoff])
    assert graph.graph["a"]["b"]["edge_type"] == "data_flow"
    assert graph.graph["a"]["b"]["confidence"] == 0.7
    assert graph.graph["a"]["b"]["handoff"] == handoff


def test_handoff_attaches_to_pre_existing_structural_edge_without_overwriting_it():
    # (a, b) already has a structural edge (from parent_id) before the data_flow
    # pass runs. The Handoff for that same pair must NOT downgrade edge_type/
    # confidence away from structural -- but it also must not be silently
    # dropped, since detectors read handoff/loss_report off graph edges.
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    handoff = Handoff(
        from_event_id="a", to_event_id="b", carried_content="x", mode="text",
        confidence=0.6, loss_report=LossReport(fraction_transferred=1.0),
    )
    graph = build_graph([a, b], [handoff])
    assert graph.graph["a"]["b"]["edge_type"] == "structural"
    assert graph.graph["a"]["b"]["confidence"] == 1.0
    assert graph.graph["a"]["b"]["handoff"] == handoff


def test_temporal_fallback_when_no_structural_or_data_flow_edge():
    a = _event("a", "ba", 0)
    b = _event("b", "sa", 5)  # no parent_id link, no handoff
    graph = build_graph([a, b], [])
    assert graph.graph["a"]["b"]["edge_type"] == "temporal"
    assert graph.graph["a"]["b"]["confidence"] == 0.2


def test_no_temporal_edge_when_that_specific_pair_already_has_an_edge():
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    graph = build_graph([a, b], [])
    # (a, b) already has a structural edge -- must not be overwritten by the temporal pass
    assert graph.graph["a"]["b"]["edge_type"] == "structural"


def test_temporal_backbone_connects_despite_unrelated_data_flow_edge():
    # Regression test for a real bug found during Week 4 design: x->c is an
    # UNRELATED data_flow edge that gives c a nonzero in-degree before the
    # temporal pass runs. The old rule ("only add temporal if cur's overall
    # in-degree is 0") would then skip connecting b->c at all, fragmenting
    # the chronological backbone. The fix checks the SPECIFIC (b, c) pair.
    x = _event("x", "unrelated_agent", -100)
    a = _event("a", "sa", 0)
    b = _event("b", "architect", 5)
    c = _event("c", "qa", 10)
    handoff = Handoff(
        from_event_id="x", to_event_id="c", carried_content="y", mode="text",
        confidence=0.6, loss_report=LossReport(fraction_transferred=1.0),
    )
    graph = build_graph([x, a, b, c], [handoff])
    assert graph.graph.has_edge("b", "c"), "b->c temporal edge must exist despite c already having an unrelated data_flow in-edge"
    assert graph.graph["b"]["c"]["edge_type"] == "temporal"


def test_events_by_id_populated():
    a = _event("a", "ba", 0)
    graph = build_graph([a], [])
    assert graph.events_by_id["a"] is a


def test_path_confidence_is_min_over_a_mixed_path():
    a = _event("a", "sa", 0)
    b = _event("b", "architect", 5, parent_id="a")  # structural, confidence 1.0
    handoff = Handoff(
        from_event_id="b", to_event_id="c", carried_content="x", mode="text",
        confidence=0.6, loss_report=LossReport(fraction_transferred=1.0),
    )
    c = _event("c", "qa", 10)
    graph = build_graph([a, b, c], [handoff])
    assert path_confidence(graph, ["a", "b", "c"]) == 0.6  # min(1.0, 0.6)


def test_path_confidence_is_none_for_a_purely_temporal_path():
    a = _event("a", "ba", 0)
    b = _event("b", "sa", 5)
    graph = build_graph([a, b], [])  # only a temporal edge connects them
    assert path_confidence(graph, ["a", "b"]) is None


def test_path_confidence_is_none_for_a_disconnected_path():
    a = _event("a", "ba", 0)
    graph = build_graph([a], [])
    assert path_confidence(graph, ["a", "nonexistent"]) is None
