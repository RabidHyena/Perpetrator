from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Handoff, LossReport, Payload, PayloadMessage


def test_payload_flat_text_joins_message_contents_in_order():
    p = Payload(messages=[
        PayloadMessage(role="system", content="You are helpful. "),
        PayloadMessage(role="user", content="Hi"),
    ])
    assert p.flat_text() == "You are helpful. Hi"
    assert p.truncated_at_capture is False


def test_payload_message_is_json_is_per_message_not_per_payload():
    p = Payload(messages=[
        PayloadMessage(role="user", content="plain text", is_json=False),
        PayloadMessage(role="assistant", content='{"ok": true}', is_json=True),
    ])
    assert p.messages[0].is_json is False
    assert p.messages[1].is_json is True


def test_event_round_trip_json():
    ev = Event(
        id="span-1",
        trace_id="trace-1",
        parent_id=None,
        agent="ba",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 7, 12, tzinfo=timezone.utc),
        t_end=datetime(2026, 7, 12, 0, 0, 5, tzinfo=timezone.utc),
        inputs=Payload(messages=[PayloadMessage(role="user", content="prompt")]),
        outputs=Payload(messages=[PayloadMessage(role="assistant", content="completion")]),
        tokens_in=10,
        tokens_out=20,
        tokens_unreliable=False,
        cost_usd=None,
        status="ok",
        attrs={"gen_ai.request.model": "some-model"},
    )
    dumped = ev.model_dump_json()
    restored = Event.model_validate_json(dumped)
    assert restored == ev
    assert restored.inputs.flat_text() == "prompt"
    assert restored.kind == EventKind.LLM_CALL


def test_event_kind_has_no_handoff_member():
    # spec 3.1: handoff is a Week 3 inference, not a raw EventKind — must not exist here.
    assert not hasattr(EventKind, "HANDOFF")


def test_loss_report_defaults():
    lr = LossReport(fraction_transferred=0.8)
    assert lr.lost_fields == []
    assert lr.lost_sections == []
    assert lr.truncated_at_capture_involved is False


def test_handoff_round_trip_json():
    h = Handoff(
        from_event_id="span-a",
        to_event_id="span-b",
        carried_content="exports: FooBar",
        mode="structured",
        confidence=0.9,
        loss_report=LossReport(fraction_transferred=0.75, lost_fields=["imports"]),
    )
    dumped = h.model_dump_json()
    restored = Handoff.model_validate_json(dumped)
    assert restored == h
    assert restored.mode == "structured"


def test_root_cause_hypothesis_roundtrips_through_json():
    from perpetrator.models import Evidence, RootCauseHypothesis

    hyp = RootCauseHypothesis(
        chain=["e1", "e2", "e3"],
        failure_type="loop",
        confidence=0.5,
        narrative="agent X repeated a call signature 2 times",
        evidence=[Evidence(event_id="e2", quote="core=...", field="inputs")],
        detector="loop",
    )
    restored = RootCauseHypothesis.model_validate_json(hyp.model_dump_json())
    assert restored == hyp


def test_event_outcome_defaults_to_none():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert e.outcome is None


def test_event_outcome_accepts_failure_and_roundtrips():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
        outcome="failure",
    )
    restored = Event.model_validate_json(e.model_dump_json())
    assert restored.outcome == "failure"


def test_event_control_transfer_defaults_to_none():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert e.transfer.control_transfer is None


def test_event_control_transfer_accepts_dispatch_and_roundtrips():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload, TransferMechanics

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
        transfer=TransferMechanics(control_transfer="dispatch"),
    )
    restored = Event.model_validate_json(e.model_dump_json())
    assert restored.transfer.control_transfer == "dispatch"


def test_event_control_transfer_accepts_cycle_back_and_linear():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload, TransferMechanics

    base = dict(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    e1 = Event(**base, transfer=TransferMechanics(control_transfer="cycle_back"))
    e2 = Event(**base, transfer=TransferMechanics(control_transfer="linear"))
    assert Event.model_validate_json(e1.model_dump_json()).transfer.control_transfer == "cycle_back"
    assert Event.model_validate_json(e2.model_dump_json()).transfer.control_transfer == "linear"


def test_event_dispatch_index_defaults_to_none():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert e.transfer.dispatch_index is None


def test_event_dispatch_index_accepts_int_and_roundtrips():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload, TransferMechanics

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="file_generator", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
        transfer=TransferMechanics(dispatch_index=2),
    )
    restored = Event.model_validate_json(e.model_dump_json())
    assert restored.transfer.dispatch_index == 2
