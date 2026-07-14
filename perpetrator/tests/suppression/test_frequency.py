from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background


def _make_event(event_id: str, text: str) -> Event:
    return Event(
        id=event_id,
        trace_id="t1",
        parent_id=None,
        agent="agent",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        inputs=Payload(messages=[PayloadMessage(role="user", content=text)]),
        outputs=Payload(),
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        status="ok",
    )


_SHARED = "SYSTEM PROMPT SHARED VERBATIM ACROSS EVERY CALL IN THIS RUN--PAD-EXTRA"  # len 70+


def test_find_background_flags_shingle_despite_different_variable_prefixes():
    # THE critical case a fixed-grid design fails: same shared text, but each
    # event has a DIFFERENT-length variable prefix in front of it, so `_SHARED`
    # starts at a different absolute offset in every event.
    events = [
        _make_event("e1", "agent-ba: " + _SHARED),        # prefix len 10
        _make_event("e2", "agent-sa-iter2: " + _SHARED),  # prefix len 16
        _make_event("e3", "x: " + _SHARED),                # prefix len 3
    ]
    index = find_background(events, shingle_size=20, min_event_count=3)
    # a 20-char window taken from well inside _SHARED (clear of any prefix
    # boundary effects) must be flagged regardless of the differing prefixes.
    inner_shingle = _SHARED[15:35]
    assert index.is_background_block(inner_shingle)


def test_find_background_does_not_flag_shingle_seen_in_too_few_events():
    events = [
        _make_event("e1", "A" * 20 + " tail-one"),
        _make_event("e2", "B" * 20 + " tail-two"),
    ]
    index = find_background(events, shingle_size=20, min_event_count=3)
    assert not index.is_background_block("A" * 20)


def test_strip_background_removes_shared_text_despite_phase_shift():
    # NOTE: prefixes/suffixes below were adjusted from the brief's literal
    # "ba: "/"sa-2: "/"z: " and "UNIQUE-CONTENT-ONE/TWO/THREE" strings, which
    # all coincidentally ended in the same ": " (prefixes) and all started
    # with the same 15-char "UNIQUE-CONTENT-" (suffixes). Those accidental
    # shared substrings straddle the shingle-window boundary and get counted
    # across all 3 events too, spuriously flagging part of the prefix/suffix
    # as background -- a test-data artifact unrelated to the phase-shift
    # property under test. Distinct trailing prefix chars and non-shared
    # suffix prefixes below remove the artifact without touching frequency.py.
    events = [
        _make_event("e1", "ba-" + _SHARED + "UNIQ1-ALPHA-XYZ"),
        _make_event("e2", "sa-second#" + _SHARED + "DIFF2-BETA-ABC"),
        _make_event("e3", "z~" + _SHARED + "VARY3-GAMMA-QRS"),
    ]
    index = find_background(events, shingle_size=20, min_event_count=3)
    stripped = index.strip_background("ba-" + _SHARED + "UNIQ1-ALPHA-XYZ")
    assert "UNIQ1-ALPHA-XYZ" in stripped
    assert _SHARED[15:35] not in stripped
