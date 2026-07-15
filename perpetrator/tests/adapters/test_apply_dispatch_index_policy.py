from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload
from perpetrator.adapters import apply_dispatch_index_policy


def _event(event_id: str, agent: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent, kind=EventKind.LLM_CALL,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_apply_dispatch_index_policy_sets_dispatch_index_from_the_given_policy():
    events = [_event("a", "file_generator"), _event("b", "qa")]
    policy = lambda e: 2 if e.agent == "file_generator" else None

    result = apply_dispatch_index_policy(events, policy)

    assert result[0].dispatch_index == 2
    assert result[1].dispatch_index is None


def test_apply_dispatch_index_policy_does_not_mutate_the_original_events():
    events = [_event("a", "file_generator")]
    apply_dispatch_index_policy(events, lambda e: 0)
    assert events[0].dispatch_index is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_dispatch_index_stays_none():
    events = [_event("a", "file_generator")]
    assert events[0].dispatch_index is None
