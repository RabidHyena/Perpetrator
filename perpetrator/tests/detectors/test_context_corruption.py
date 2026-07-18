from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.context_corruption import ContextCorruptionDetector, MAX_CORRUPTION_CONFIDENCE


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


def _block(prefix: str, index: int) -> str:
    """One 20-char block matching match_text's default min_block_size
    (perpetrator.extraction.text) so it either transfers whole or is lost
    whole -- prefix + zero-padded index, right-padded with 'x' to 20 chars.
    Always has >=4 alpha chars (the prefix, plus 'x' itself is alphabetic),
    i.e. never pure markup under _is_pure_markup."""
    core = f"{prefix}{index:03d}"
    return core + "x" * (20 - len(core))


# Exactly 20 chars (match_text's block size) of pure HTML-tag syntax --
# strips to whitespace only (0 alpha chars) under _is_pure_markup, modeling
# the one genuinely-content-free residual candidate found in the Task 3.3
# gate's full-content review (research/week5/task3-candidacy-extension-gate.md).
_MARKUP_BLOCK = "  </script>\n</body>\n"
assert len(_MARKUP_BLOCK) == 20


def _text_with_lost_blocks(n_blocks: int, lost: dict[int, str]) -> tuple[str, str]:
    """Build an n_blocks*20-char source text from distinct 20-char filler
    blocks, with the blocks at the given positions replaced by the caller's
    content and withheld from the recipient text. Gives exact control over
    which block position(s) become D2's lost_spans and what they contain,
    while keeping fraction_transferred high whenever few positions are lost
    -- so the lost_spans OR-clause under test, not the fraction_transferred
    threshold, is what actually decides candidacy."""
    blocks = [lost.get(i, _block("FILL", i)) for i in range(n_blocks)]
    a_text = "".join(blocks)
    b_text = "".join(blk for i, blk in enumerate(blocks) if i not in lost)
    return a_text, b_text


def _graph_with_high_fraction_but_nonempty_lost_spans_reaching_a_failure():
    # 9 of 10 blocks transfer (fraction_transferred=0.9, well above
    # loss_threshold=0.5); the one lost block carries real content, so it
    # must still grant candidacy on its own via the lost_spans OR-clause.
    a_text, b_text = _text_with_lost_blocks(10, {5: _block("REAL", 5)})
    a = _event("a", "sa", 0, out_text=a_text)
    b = _event("b", "architect", 5, in_text=b_text, parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    return build_graph([a, b, c], [])


def _graph_with_lossless_handoff_reaching_a_failure():
    # Full transfer (fraction_transferred=1.0, lost_spans==[]) -- must not
    # become a candidate just because the predicate grew extra OR-clauses.
    text = "".join(_block("FILL", i) for i in range(5))
    a = _event("a", "sa", 0, out_text=text)
    b = _event("b", "architect", 5, in_text=text, parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    return build_graph([a, b, c], [])


def _graph_with_pure_markup_lost_spans_reaching_a_failure():
    # 9 of 10 blocks transfer; the one lost block is pure HTML-tag syntax
    # with no identifiable content -- must NOT grant candidacy.
    a_text, b_text = _text_with_lost_blocks(10, {5: _MARKUP_BLOCK})
    a = _event("a", "sa", 0, out_text=a_text)
    b = _event("b", "architect", 5, in_text=b_text, parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    return build_graph([a, b, c], [])


def _graph_with_mixed_lost_spans_reaching_a_failure():
    # 8 of 10 blocks transfer; two NON-adjacent blocks are lost (so
    # _contiguous_lost_spans reports them as two separate spans), one pure
    # markup and one real content -- must still grant candidacy via the real one.
    a_text, b_text = _text_with_lost_blocks(10, {2: _MARKUP_BLOCK, 6: _block("REAL", 6)})
    a = _event("a", "sa", 0, out_text=a_text)
    b = _event("b", "architect", 5, in_text=b_text, parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    return build_graph([a, b, c], [])


def _graph_with_lossy_handoff_reaching_a_failure():
    # Ordinary severe-loss shape (same fixture as
    # test_fires_when_severe_loss_reaches_a_downstream_status_failure, factored
    # out as a graph-returning helper): fraction_transferred=0.2, well below
    # loss_threshold, reaching a downstream status failure. Exercises the
    # plain candidacy path (not the lost_spans-alone OR-clause edge cases
    # above), so evidence citing lost_content is checked against D2's most
    # ordinary firing shape.
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    return build_graph([a, b, c], [])


def test_d2_evidence_cites_what_was_lost_not_only_what_was_carried():
    graph = _graph_with_lossy_handoff_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert hypotheses
    fields = {e.field for h in hypotheses for e in h.evidence}
    assert "lost_content" in fields, "D2 must cite the lost material it is accusing"


def test_d2_candidacy_fires_on_lost_spans_alone_even_with_high_fraction():
    # A single lost fact out of many can carry fraction_transferred well
    # above loss_threshold (0.5) -- lost_spans must still grant candidacy,
    # mirroring the existing bool(lost_fields) exemption for structured mode,
    # as long as the lost content isn't pure markup (_is_pure_markup).
    graph = _graph_with_high_fraction_but_nonempty_lost_spans_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert hypotheses, "a non-empty, non-markup lost_spans must grant candidacy regardless of fraction_transferred"


def test_d2_negative_control_stays_clean_with_extended_predicate():
    # A handoff with NO loss (lost_spans empty, fraction=1.0) must not become
    # a candidate just because the predicate grew extra OR-clauses.
    graph = _graph_with_lossless_handoff_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert not hypotheses


def test_d2_candidacy_does_not_fire_when_lost_spans_are_pure_markup():
    # A lost_spans list whose only entry is code-fence/HTML-tag syntax with
    # no identifiable content (_is_pure_markup) must NOT grant candidacy --
    # this is the narrowing derived from the Task 3.3 gate's full-content
    # review (research/week5/task3-candidacy-extension-gate.md).
    graph = _graph_with_pure_markup_lost_spans_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert not hypotheses, "a lost_spans list that is entirely pure markup must not grant candidacy"


def test_d2_candidacy_fires_via_the_real_span_in_a_mixed_lost_spans_list():
    # A lost_spans list containing BOTH a pure-markup fragment and a real
    # fragment must still grant candidacy -- any() over the non-markup
    # fragments is enough, one pure-markup entry doesn't poison the rest.
    graph = _graph_with_mixed_lost_spans_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert hypotheses, "a mixed lost_spans list must still grant candidacy via its non-markup entry"


# _lossy_output_text() truncated to the first 50 chars is documented (see
# _lossy_output_text's own docstring) to yield a measured block-containment
# fraction of exactly 0.2, so match_text's confidence formula
# (perpetrator.extraction.text: min(0.85, 0.3 + 0.55 * fraction)) is
# reproduced here rather than re-deriving it from the detector's output --
# this lets the self-case tests below assert the EXACT expected confidence
# value, not just "a hypothesis exists".
_EXPECTED_HANDOFF_CONFIDENCE = min(0.85, 0.3 + 0.55 * 0.2)


def test_d2_fires_when_handoff_recipient_is_itself_the_failure():
    # The addressed-injection substrate's shape (spec 3.3/4.5, the
    # researcher->checker handoff): the lossy handoff's recipient is ITSELF
    # the failing event, with no further downstream hop at all.
    # _find_downstream_failure only ever looked at STRICT descendants
    # (nx.descendants never includes from_event_id itself), so it returned
    # None here and D2 produced zero candidates -- invisible for 5 weeks
    # because no Corpus v1 trace has this shape (every corruption source's
    # recipient there has a distinct, LATER failure downstream). Must now
    # produce a hypothesis whose confidence is the handoff's own confidence
    # directly (capped by MAX_CORRUPTION_CONFIDENCE) -- NOT computed via
    # path_confidence, which is structurally undefined (returns None) for
    # the resulting single-node, zero-edge path.
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a", status="error")
    graph = build_graph([a, b], [])

    hyps = ContextCorruptionDetector().detect(graph)

    assert len(hyps) == 1
    assert hyps[0].chain == ["a", "b"]
    assert hyps[0].confidence == min(MAX_CORRUPTION_CONFIDENCE, _EXPECTED_HANDOFF_CONFIDENCE)


def test_d2_self_failure_at_earlier_timestamp_wins_over_later_distinct_downstream_failure():
    # Reproduces the EXACT regression mechanism found while measuring the
    # naive fix's radius before applying it (week2-fix-2-wordcount.json,
    # pair ('abd9e4b3a721231b', '05a7d8f5d4eafaa9')): the recipient (b) is
    # ITSELF a failure at an EARLIER t_start, AND a distinct genuine failure
    # (c) exists further downstream at a LATER t_start. min(key=t_start)
    # must pick the self-failure (b) exactly as it would have picked the
    # earlier of two genuine descendant failures -- but the resulting
    # single-node path (b to itself) must route through the self-case
    # confidence formula, not path_confidence. A fix that only makes
    # _find_downstream_failure self-inclusive WITHOUT also special-casing
    # the confidence computation would regress here: path_confidence(graph,
    # [b]) returns None (len(path) < 2), and the `chain_confidence is None:
    # continue` branch would silently DROP this candidate entirely -- the
    # second gap the naive fix's radius measurement surfaced.
    full_output = _lossy_output_text()
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "qa", 5, in_text=full_output[:50], parent_id="a", status="error")
    c = _event("c", "code_fixer", 3000, parent_id="b", status="error")
    graph = build_graph([a, b, c], [])

    hyps = ContextCorruptionDetector().detect(graph)

    assert len(hyps) == 1
    assert hyps[0].chain == ["a", "b"], "must route to the self-failure (b), not the later distinct downstream failure (c)"
    assert hyps[0].confidence == min(MAX_CORRUPTION_CONFIDENCE, _EXPECTED_HANDOFF_CONFIDENCE)


def test_d2_multi_hop_only_case_still_uses_path_confidence_unchanged():
    # Regression guard: when the recipient is NOT itself a failure and only
    # a later, distinct descendant is (the OLD, only-previously-supported
    # shape), D2 must still route confidence through path_confidence exactly
    # as before the self-inclusive fix -- this shape must be entirely
    # unaffected by making _find_downstream_failure self-inclusive.
    graph = _graph_with_lossy_handoff_reaching_a_failure()

    hyps = ContextCorruptionDetector().detect(graph)

    assert len(hyps) == 1
    assert hyps[0].chain == ["a", "b", "c"]
    assert hyps[0].confidence == min(MAX_CORRUPTION_CONFIDENCE, _EXPECTED_HANDOFF_CONFIDENCE)
