import pytest

pytest.importorskip("datasketch")

from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background
from perpetrator.extraction.text_fuzzy import MINHASH_SEED, match_text_fuzzy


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


def test_match_text_fuzzy_finds_near_duplicate_paraphrased_block():
    # Near-duplicate (a few words changed), NOT an exact copy -- something
    # exact substring/block matching (match_text) would miss but MinHash
    # Jaccard similarity catches. This is the actual capability MinHash
    # exists for; the pre-fix test suite never actually exercised it.
    original = "The QA report says three tests failed on line 42 of app.py today"
    paraphrased = "The QA report states three tests failed on line 42 of app.py now"
    a = _event("qa-1", "qa", original, is_output=True)
    b = _event("fixer-1", "code_fixer", f"Please fix this: {paraphrased}", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text_fuzzy(a, b, background, min_block_size=20, similarity_threshold=0.3)
    assert handoff is not None
    assert handoff.mode == "text"


def test_minhash_seed_is_fixed():
    assert MINHASH_SEED == 42
