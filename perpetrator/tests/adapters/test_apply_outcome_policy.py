from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload
from perpetrator.adapters import apply_outcome_policy


def _event(event_id: str, agent: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent, kind=EventKind.LLM_CALL,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_apply_outcome_policy_sets_outcome_from_the_given_policy():
    events = [_event("a", "qa"), _event("b", "code_fixer")]

    def policy(e: Event) -> str | None:
        return "failure" if e.agent == "qa" else None

    result = apply_outcome_policy(events, policy)

    assert result[0].outcome == "failure"
    assert result[1].outcome is None


def test_apply_outcome_policy_does_not_mutate_the_original_events():
    events = [_event("a", "qa")]
    apply_outcome_policy(events, lambda e: "failure")
    assert events[0].outcome is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_outcome_stays_none():
    events = [_event("a", "qa")]
    assert events[0].outcome is None
