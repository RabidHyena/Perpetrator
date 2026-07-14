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


def test_match_text_finds_partial_block_carry_via_block_fraction():
    block1 = "AAAAAAAAAAAAAAAAAAAA"  # 20 chars
    block2 = "BBBBBBBBBBBBBBBBBBBB"  # 20 chars
    block3 = "CCCCCCCCCCCCCCCCCCCC"  # 20 chars
    a_text = block1 + block2 + block3
    a = _event("out-1", "qa", a_text, is_output=True)
    # b carries block1 and block2 verbatim but wrapped in different
    # surrounding text (NOT as one contiguous substring of a_text), and does
    # NOT carry block3 at all -- exercises the block-fraction fallback, not
    # the exact-whole-string fast path.
    b_text = f"intro text {block1} middle text {block2} the end, no block3 here"
    b = _event("in-1", "fixer", b_text, is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20, similarity_threshold=0.5)
    assert handoff is not None
    assert handoff.mode == "text"
    assert 0.5 <= handoff.loss_report.fraction_transferred < 1.0
