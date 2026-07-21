from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, TransferMechanics
from perpetrator.adapters import apply_transfer_policy


def _event(event_id: str, agent: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent, kind=EventKind.LLM_CALL,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_apply_transfer_policy_sets_control_transfer_from_the_given_policy():
    events = [_event("a", "file_generator"), _event("b", "qa")]

    def policy(e: Event) -> TransferMechanics:
        return TransferMechanics(control_transfer="dispatch") if e.agent == "file_generator" else TransferMechanics()

    result = apply_transfer_policy(events, policy)

    assert result[0].transfer.control_transfer == "dispatch"
    assert result[1].transfer.control_transfer is None


def test_apply_transfer_policy_does_not_mutate_the_original_events_control_transfer():
    events = [_event("a", "file_generator")]
    apply_transfer_policy(events, lambda e: TransferMechanics(control_transfer="dispatch"))
    assert events[0].transfer.control_transfer is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_control_transfer_stays_none():
    events = [_event("a", "file_generator")]
    assert events[0].transfer.control_transfer is None


def test_apply_transfer_policy_sets_dispatch_index_from_the_given_policy():
    events = [_event("a", "file_generator"), _event("b", "qa")]

    def policy(e: Event) -> TransferMechanics:
        return TransferMechanics(dispatch_index=2) if e.agent == "file_generator" else TransferMechanics()

    result = apply_transfer_policy(events, policy)

    assert result[0].transfer.dispatch_index == 2
    assert result[1].transfer.dispatch_index is None


def test_apply_transfer_policy_does_not_mutate_the_original_events_dispatch_index():
    events = [_event("a", "file_generator")]
    apply_transfer_policy(events, lambda e: TransferMechanics(dispatch_index=0))
    assert events[0].transfer.dispatch_index is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_dispatch_index_stays_none():
    events = [_event("a", "file_generator")]
    assert events[0].transfer.dispatch_index is None
