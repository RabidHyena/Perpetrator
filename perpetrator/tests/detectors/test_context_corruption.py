from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.context_corruption import ContextCorruptionDetector


def _lossy_output_text() -> str:
    """200-char output built from ten distinct 20-char blocks so
    match_text's exact block-containment check (perpetrator.extraction.text)
    measures a genuine partial-loss fraction on truncation. A homogeneous
    string (e.g. "A" * 200, as originally drafted here) breaks this: with
    only one distinct 20-char block, ANY truncated prefix >= 20 chars still
    contains that block verbatim, so fraction_transferred comes out 1.0
    regardless of how much was actually truncated -- verified directly
    against match_text before changing this fixture. Truncating this text
    to the first 50 chars yields a measured block-containment fraction of
    0.2 (2 of 10 blocks survive intact), which is both < loss_threshold
    (0.5, "severe loss") and >= weak_match_threshold (0.15, so D2's internal
    extract_handoffs pass still returns a Handoff to examine)."""
    return "".join(f"BLOCK{i:03d}" + "x" * 12 for i in range(10))


def _event(event_id: str, agent: str, offset: int, status: str = "ok", outcome: str | None = None,
           parent_id: str | None = None, out_text: str = "", in_text: str = "") -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    outputs = Payload(messages=[PayloadMessage(role="assistant", content=out_text)]) if out_text else Payload()
    inputs = Payload(messages=[PayloadMessage(role="user", content=in_text)]) if in_text else Payload()
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=inputs, outputs=outputs,
        tokens_in=None, tokens_out=None, cost_usd=None, status=status, outcome=outcome,
    )


def test_no_hypothesis_when_no_downstream_failure():
    # severe loss, but nothing downstream ever fails (no status error, no outcome=="failure") -- must NOT fire
    # (this mirrors week2-fix-3-todo-inject.json's negative-control shape)
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50])  # only 25% survived
    graph = build_graph([a, b], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert hyps == []


def test_fires_when_severe_loss_reaches_a_downstream_status_failure():
    # this is the shape Extraction's default threshold would MISS entirely
    # (measured directly on week2-fix-4-wordcount-inject.json: 28% block match,
    # below the default 0.5 similarity_threshold, so no Handoff is produced at
    # all with the default -- D2's internal weak-match pass is what finds it)
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert len(hyps) == 1
    assert hyps[0].failure_type == "context_corruption"
    assert hyps[0].detector == "context_corruption"
    assert "a" in hyps[0].chain and "c" in hyps[0].chain


def test_fires_via_outcome_signal_when_status_is_ok():
    # the business-level failure signal (Point 1's resolution) -- status stays
    # "ok" (the LLM call itself succeeded), but outcome=="failure" (a caller
    # already applied an outcome policy) is enough on its own
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="ok", outcome="failure", parent_id="b")
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert len(hyps) == 1
    assert "c" in hyps[0].chain


def test_does_not_fire_when_only_a_purely_temporal_path_connects_source_to_failure():
    # a and c are far apart with nothing connecting them but the temporal
    # backbone (no parent_id, no handoff between the corrupted pair and the
    # failure) -- per spec 3.3/plan Point 4, a purely-temporal path asserts
    # nothing, so D2 must not fire even though a "failure" technically exists later
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50])  # NOT parent_id-linked to a
    c = _event("c", "qa", 3000, status="error")  # NOT parent_id-linked to b, no handoff either
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert hyps == []


def test_excludes_truncated_at_capture_handoffs():
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    a.outputs.truncated_at_capture = True
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert hyps == [], "capture-time truncation must be excluded from corruption verdicts (spec 2, 4.2 point 4)"
