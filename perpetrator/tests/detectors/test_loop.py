from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.loop import LoopDetector


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None, user_msg: str = "") -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    messages = [PayloadMessage(role="user", content=user_msg)] if user_msg else []
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=messages), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_no_hypothesis_below_repeat_threshold():
    events = [_event("a", "qa", 0, user_msg="verdict?")]
    graph = build_graph(events, [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []


def test_fires_at_default_threshold_with_low_confidence():
    # two qa visits, same core -- the minimum that can fire (spec's own literal N-repeats mechanism).
    # a and b are connected only by a temporal edge, but that edge is NOT part of the
    # entry path (a is the first occurrence, has no predecessors at all) -- confidence
    # here comes entirely from the repeat-count formula, not graph edges.
    a = _event("a", "qa", 0, user_msg="verdict?")
    b = _event("b", "qa", 300, user_msg="verdict?")
    graph = build_graph([a, b], [])
    hyps = LoopDetector().detect(graph)
    assert len(hyps) == 1
    assert hyps[0].failure_type == "loop"
    assert hyps[0].detector == "loop"
    assert 0.3 <= hyps[0].confidence <= 0.4
    assert "observed repetition" in hyps[0].narrative.lower() or "not confirmation" in hyps[0].narrative.lower()
    assert "a" in hyps[0].chain and "b" in hyps[0].chain


def test_confidence_increases_with_more_repeats():
    events = [_event(f"e{i}", "qa", i * 300, user_msg="verdict?") for i in range(4)]
    graph = build_graph(events, [])
    hyps = LoopDetector().detect(graph)
    assert len(hyps) == 1
    assert hyps[0].confidence > 0.5


def test_does_not_conflate_react_subturns_within_one_node_visit_as_repeats():
    # 3 raw Events, one parent (one qa node-visit's internal tool-use scaffold) -- must NOT fire
    sub1 = _event("s1", "qa", 0, parent_id="visit-1", user_msg="ctx")
    sub2 = _event("s2", "qa", 5, parent_id="visit-1", user_msg="ctx")
    sub3 = _event("s3", "qa", 10, parent_id="visit-1", user_msg="ctx")
    graph = build_graph([sub1, sub2, sub3], [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []


def test_different_agents_with_different_signatures_do_not_merge():
    qa = _event("a", "qa", 0, user_msg="verdict?")
    fixer = _event("b", "code_fixer", 300, user_msg="fix it")
    graph = build_graph([qa, fixer], [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []


def test_entry_path_confidence_is_none_when_ancestry_is_purely_temporal():
    # root -> a is a purely temporal edge (root and a share no structural/data_flow
    # link); a and b then repeat. Confidence must come from the repeat-count formula
    # alone (entry_confidence is None), not from the temporal 0.2 (spec 3.3).
    root = _event("root", "ba", 0, user_msg="kickoff")
    a = _event("a", "qa", 300, user_msg="verdict?")
    b = _event("b", "qa", 600, user_msg="verdict?")
    graph = build_graph([root, a, b], [])
    hyps = LoopDetector().detect(graph)
    assert len(hyps) == 1
    assert 0.3 <= hyps[0].confidence <= 0.4  # unaffected by the purely-temporal root->a edge


def test_identical_calls_in_two_different_traces_are_not_one_loop():
    # A file holding two independent runs: each agent does the same thing once.
    # That is not a repeat, and clustering must not treat it as one -- the same
    # reason extraction/pruning.py buckets candidate pairs by trace_id.
    a = _event("a", "qa", 0, user_msg="verdict?")
    b = _event("b", "qa", 300, user_msg="verdict?").model_copy(update={"trace_id": "t2"})
    graph = build_graph([a, b], [])
    assert LoopDetector().detect(graph) == []


def test_identical_calls_within_one_trace_still_cluster():
    # Guard for the test above: the trace_id partition must not have disabled
    # the detector's actual signal.
    a = _event("a", "qa", 0, user_msg="verdict?")
    b = _event("b", "qa", 300, user_msg="verdict?")
    graph = build_graph([a, b], [])
    assert len(LoopDetector().detect(graph)) == 1
