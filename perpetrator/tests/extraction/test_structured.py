import json
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background
from perpetrator.extraction.structured import match_structured


def _event_with_output(event_id: str, output_text: str, is_json: bool) -> Event:
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent="architect",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(messages=[PayloadMessage(role="assistant", content=output_text, is_json=is_json)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def _event_with_input(event_id: str, input_text: str) -> Event:
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent="file_generator",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, 0, 0, 2, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 3, tzinfo=timezone.utc),
        inputs=Payload(messages=[PayloadMessage(role="user", content=input_text)]), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_match_structured_finds_carried_field_and_reports_lost_field():
    architect_output = json.dumps({
        "file_manifest": [
            {"path": "app.js", "description": "Main entrypoint", "exports": "startApp", "imports": "none"},
            {"path": "utils.js", "description": "Helper functions", "exports": "formatDate", "imports": "none"},
        ]
    })
    a = _event_with_output("architect-1", architect_output, is_json=True)
    b = _event_with_input("gen-app-js", "File to generate: app.js\nExports: startApp\nImports: none")

    background = find_background([a, b], shingle_size=20, min_event_count=999)  # nothing flagged as background
    handoff = match_structured(a, b, background)

    assert handoff is not None
    assert handoff.mode == "structured"
    assert handoff.from_event_id == "architect-1"
    assert handoff.to_event_id == "gen-app-js"
    assert "startApp" in handoff.carried_content
    assert "Main entrypoint" in handoff.loss_report.lost_fields  # not present in gen-app-js's prompt


def test_match_structured_returns_none_when_output_is_not_json():
    a = _event_with_output("a1", "just plain text, not json", is_json=False)
    b = _event_with_input("b1", "some prompt text")
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    assert match_structured(a, b, background) is None


def test_match_structured_flags_truncated_at_capture_involvement():
    architect_output = json.dumps({"file_manifest": [{"path": "app.js", "exports": "startApp"}]})
    a = _event_with_output("architect-1", architect_output, is_json=True)
    a.outputs.truncated_at_capture = True  # simulates an SDK-level capture truncation
    b = _event_with_input("gen-app-js", "File to generate: app.js\nExports: startApp")

    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_structured(a, b, background)

    assert handoff is not None
    assert handoff.loss_report.truncated_at_capture_involved is True


def test_match_structured_ignores_non_distinctive_repeated_values():
    # "none" recurs for both files' imports/exports -- empirically the most
    # common NoOB field value (found 6x across 5 real file_manifest entries
    # in week2-run-1-todo.json). It must never drive a match by itself, even
    # when it happens to literally appear in B's prompt for unrelated reasons.
    architect_output = json.dumps({
        "file_manifest": [
            {"path": "a.js", "description": "First unique file description", "exports": "none", "imports": "none"},
            {"path": "b.js", "description": "Second unique file description", "exports": "none", "imports": "none"},
        ]
    })
    a = _event_with_output("architect-1", architect_output, is_json=True)
    # gen-c-js shares NOTHING distinctive with either file entry -- it just
    # happens to contain the word "none", which must not trigger a match.
    b = _event_with_input("gen-c-js", "File to generate: c.js\nDependencies: none")
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    assert match_structured(a, b, background) is None
