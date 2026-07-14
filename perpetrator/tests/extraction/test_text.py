from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background
from perpetrator.extraction.text import match_text


def _event(event_id: str, agent: str, text: str, is_output: bool) -> Event:
    payload = Payload(messages=[PayloadMessage(role="assistant" if is_output else "user", content=text)])
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent,
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        inputs=Payload() if is_output else payload,
        outputs=payload if is_output else Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_match_text_finds_exact_substring_carry():
    shared_text = "The QA report says three tests failed on line 42 of app.py"
    a = _event("qa-1", "qa", shared_text, is_output=True)
    b = _event("fixer-1", "code_fixer", f"Please fix this: {shared_text}", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)
    assert handoff is not None
    assert handoff.mode == "text"
    assert handoff.loss_report.fraction_transferred == 1.0


def test_match_text_returns_none_for_unrelated_content():
    a = _event("a1", "qa", "completely unrelated output text about test failures", is_output=True)
    b = _event("b1", "code_fixer", "a totally different prompt about something else entirely", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)
    assert handoff is None


def test_match_text_flags_truncated_at_capture_involvement():
    shared_text = "The QA report says three tests failed on line 42 of app.py"
    a = _event("qa-1", "qa", shared_text, is_output=True)
    a.outputs.truncated_at_capture = True
    b = _event("fixer-1", "code_fixer", f"Please fix this: {shared_text}", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)
    assert handoff is not None
    assert handoff.loss_report.truncated_at_capture_involved is True
