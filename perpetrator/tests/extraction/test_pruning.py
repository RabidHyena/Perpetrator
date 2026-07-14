from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload
from perpetrator.extraction.pruning import prune_candidates


def _make_event(event_id: str, trace_id: str, start_offset: int) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=start_offset)
    return Event(
        id=event_id,
        trace_id=trace_id,
        parent_id=None,
        agent="agent",
        kind=EventKind.LLM_CALL,
        t_start=start,
        t_end=start + timedelta(seconds=1),
        inputs=Payload(),
        outputs=Payload(),
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        status="ok",
    )


def test_prune_candidates_respects_temporal_validity():
    a = _make_event("a", "t1", 0)
    b = _make_event("b", "t1", 5)
    pairs = prune_candidates([a, b], depth_window=10)
    assert (a, b) in pairs
    assert (b, a) not in pairs  # b ends after a starts -- not valid the other way


def test_prune_candidates_respects_trace_isolation():
    a = _make_event("a", "t1", 0)
    b = _make_event("b", "t2", 5)  # different trace
    pairs = prune_candidates([a, b], depth_window=10)
    assert pairs == []


def test_prune_candidates_respects_depth_window():
    events = [_make_event(f"e{i}", "t1", i) for i in range(5)]
    last = events[-1]
    pairs = prune_candidates(events, depth_window=2)
    predecessors_of_last = [a.id for a, b in pairs if b.id == last.id]
    assert len(predecessors_of_last) == 2
    assert set(predecessors_of_last) == {"e3", "e2"}  # the 2 nearest before e4
