from datetime import datetime, timezone

from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.models import Event, EventKind, Payload, PayloadMessage


def _checker_event(output_json: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id="e1", trace_id="t1", parent_id=None, agent="checker", kind=EventKind.DECISION,
        t_start=t, t_end=t,
        inputs=Payload(), outputs=Payload(messages=[PayloadMessage(role="state", content=output_json, is_json=True)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_recognizes_pass_verdict_as_success():
    event = _checker_event('{"verdict": "PASS", "explanation": "optical section is complete"}')
    assert chain_inject_outcome_policy(event) == "success"


def test_recognizes_fail_verdict_as_failure():
    event = _checker_event('{"verdict": "FAIL", "explanation": "optical path material not specified"}')
    assert chain_inject_outcome_policy(event) == "failure"


def test_returns_none_for_non_checker_agent():
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    event = Event(
        id="e2", trace_id="t1", parent_id=None, agent="writer", kind=EventKind.DECISION,
        t_start=t, t_end=t, inputs=Payload(),
        outputs=Payload(messages=[PayloadMessage(role="state", content='{"verdict": "FAIL"}', is_json=True)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert chain_inject_outcome_policy(event) is None


def test_returns_none_for_unrecognized_verdict_value():
    event = _checker_event('{"verdict": "MAYBE"}')
    assert chain_inject_outcome_policy(event) is None


def test_returns_none_when_output_is_not_json():
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    event = Event(
        id="e3", trace_id="t1", parent_id=None, agent="checker", kind=EventKind.DECISION,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert chain_inject_outcome_policy(event) is None
