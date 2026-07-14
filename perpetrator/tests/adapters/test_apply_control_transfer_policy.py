from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload
from perpetrator.adapters import apply_control_transfer_policy


def _event(event_id: str, agent: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent, kind=EventKind.LLM_CALL,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_apply_control_transfer_policy_sets_control_transfer_from_the_given_policy():
    events = [_event("a", "file_generator"), _event("b", "qa")]
    policy = lambda e: "dispatch" if e.agent == "file_generator" else None

    result = apply_control_transfer_policy(events, policy)

    assert result[0].control_transfer == "dispatch"
    assert result[1].control_transfer is None


def test_apply_control_transfer_policy_does_not_mutate_the_original_events():
    events = [_event("a", "file_generator")]
    apply_control_transfer_policy(events, lambda e: "dispatch")
    assert events[0].control_transfer is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_control_transfer_stays_none():
    events = [_event("a", "file_generator")]
    assert events[0].control_transfer is None
