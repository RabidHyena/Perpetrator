import json
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background
from perpetrator.extraction.text import match_text


def _event(event_id: str, agent: str, text: str, is_output: bool, is_json: bool = False) -> Event:
    payload = Payload(messages=[PayloadMessage(role="assistant" if is_output else "user", content=text, is_json=is_json)])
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


def test_match_text_records_contiguous_lost_spans_not_just_a_fraction():
    # A's output has three distinct 20-char-tiled regions; B's input carries
    # only the middle one. The two lost regions must come back as CONTIGUOUS
    # readable spans -- not as a bag of 20-char tiles, which no semantic
    # consumer (the --deep judge, spec 3.3) could reason about.
    head = "AUTH SPEC: tokens must expire after 900 seconds exactly here. "
    middle = "CORE: the parser reads stdin and writes stdout in one pass ok. "
    tail = "API CONTRACT: every error response is a JSON object with code. "
    a = _event("a1", "sender", head + middle + tail, is_output=True)
    b = _event("b1", "receiver", "PROMPT WRAPPER >>> " + middle + " <<< END", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20, similarity_threshold=0.15)

    assert handoff is not None
    assert 0.0 < handoff.loss_report.fraction_transferred < 1.0
    assert any("AUTH SPEC" in span for span in handoff.loss_report.lost_spans)
    assert any("API CONTRACT" in span for span in handoff.loss_report.lost_spans)
    # contiguity: the auth span is one readable run, not many 20-char shards
    auth_span = next(s for s in handoff.loss_report.lost_spans if "AUTH SPEC" in s)
    assert len(auth_span) > 20


def test_match_text_reports_no_lost_spans_when_everything_transferred():
    a = _event("a2", "sender", "the complete payload travels verbatim to the recipient here", is_output=True)
    b = _event("b2", "receiver", "WRAPPER the complete payload travels verbatim to the recipient here END", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20, similarity_threshold=0.5)

    assert handoff is not None
    assert handoff.loss_report.fraction_transferred == 1.0
    assert handoff.loss_report.lost_spans == []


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


def test_match_text_finds_json_encoded_source_carried_into_plain_text_destination():
    # Repro 1 (fix-match-text-brief.md): A's output is a JSON message (real
    # content JSON-encoded -- real newlines become "\\n", non-ASCII becomes
    # "\\uXXXX"). B's input is plain prose containing the SAME (decoded)
    # value verbatim. Block-tiling A's still-encoded flat_text() can never
    # align against B's unwrapped plain text -- a structural false-loss, the
    # same bug class as match_structured's escape-mismatch (commit 38d6588),
    # just in match_text's block-tiling shape.
    value = "# Business Requirements Document\n\nOverview — café ready for review"
    a_content = json.dumps({"brd_doc": value})
    a = _event("a1", "architect", a_content, is_output=True, is_json=True)
    b_content = f"Here is the doc: {value} -- please review"
    b = _event("b1", "file_generator", b_content, is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)

    assert handoff is not None
    assert handoff.loss_report.fraction_transferred == 1.0
    assert handoff.loss_report.lost_spans == []


def test_match_text_finds_plain_text_source_carried_into_json_encoded_destination():
    # Repro 2 (fix-match-text-brief.md): reversed direction -- A's output is
    # plain text (real newlines), B's input is a JSON message (the same
    # value JSON-encoded). Same false-loss, same root cause, opposite side.
    value = "Step 1: build\nStep 2: ship — done\n├── deployed"
    a = _event("a2", "sender", value, is_output=True)
    b_content = json.dumps({"prior_notes": value, "extra": "context"})
    b = _event("b2", "receiver", b_content, is_output=False, is_json=True)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)

    assert handoff is not None
    assert handoff.loss_report.fraction_transferred == 1.0
    assert handoff.loss_report.lost_spans == []


def test_match_text_still_reports_genuine_loss_alongside_json_encoded_carry():
    # The fix must not create false negatives: A's output is a JSON message
    # with two field values -- one that genuinely reaches B (also JSON, but
    # under a different key), and one that reaches B under NO representation
    # at all. The orphan value must still show up as lost, not get swallowed
    # by the decode-symmetry fix.
    value_transferred = "shared config values: timeout thirty seconds max retries three total ok"
    value_lost = "utterly unique orphan payload about nothing shared with anyone anywhere else at all"
    a_content = json.dumps({"transferred": value_transferred, "orphan": value_lost})
    a = _event("a3", "architect", a_content, is_output=True, is_json=True)
    b_content = f"Received update: {value_transferred} thanks"
    b = _event("b3", "file_generator", b_content, is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20, similarity_threshold=0.3)

    assert handoff is not None
    assert handoff.loss_report.fraction_transferred < 1.0
    lost_text = " ".join(handoff.loss_report.lost_spans)
    assert "utterly unique orphan" in lost_text
    assert "shared config values" not in lost_text


def test_match_text_pattern_c_genuine_loss_preserved_when_neither_side_is_json():
    # Guards against the fix becoming too permissive: with NEITHER side
    # is_json (mirrors the real week2-run-10-jobqueue.json case verified in
    # fix-match-text-brief.md, where the SLA line is genuinely absent from
    # the recipient's input, not just differently escaped), the loss must
    # still be reported.
    included = "Dashboard shows recent job status history for the team here"
    excluded = "Dashboard updates in real time with a five second delay noted"
    a = _event("a4", "architect", f"{included} {excluded}", is_output=True)
    b = _event("b4", "file_generator", f"Spec notes: {included}", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20, similarity_threshold=0.3)

    assert handoff is not None
    assert handoff.loss_report.fraction_transferred < 1.0
    lost_text = " ".join(handoff.loss_report.lost_spans)
    assert "real time" in lost_text or "five second delay" in lost_text
