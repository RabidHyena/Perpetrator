from __future__ import annotations

import json

from perpetrator.models import Event, Handoff, LossReport, Payload
from perpetrator.suppression import BackgroundIndex
from perpetrator.extraction.structured import _flatten_json_values


def _matchable_text(payload: Payload) -> str:
    """Like Payload.flat_text(), except each is_json message is JSON-decoded
    and its string leaf values flattened into real-character text first
    (real newlines/unicode, not "\\n"/"\\uXXXX" escapes) -- the same
    decode-symmetry fix as match_structured's (commit 38d6588), adapted to
    match_text's block-tiling shape rather than field-value matching.
    Without this, block-tiling A's still-JSON-encoded flat_text() can never
    align against a plain-text counterpart, a structural false-loss (see
    fix-match-text-brief.md's Repro 1/2). Reuses match_structured's
    `_flatten_json_values` rather than duplicating it -- both live under
    perpetrator.extraction and it's the exact same flattening need.

    For a Payload with no is_json messages, this is byte-identical to
    flat_text() -- verified by the pre-existing test_text.py suite passing
    unchanged. A message flagged is_json that fails to parse falls back to
    its raw content (defensive; ingest already guarantees is_json messages
    parse)."""
    parts: list[str] = []
    for m in payload.messages:
        if not m.is_json:
            parts.append(m.content)
            continue
        try:
            decoded = json.loads(m.content)
        except json.JSONDecodeError:
            parts.append(m.content)
            continue
        parts.append("".join(_flatten_json_values(decoded)))
    return "".join(parts)


def _ngram_blocks(text: str, block_size: int) -> list[str]:
    return [text[i : i + block_size] for i in range(0, len(text), block_size) if len(text[i : i + block_size]) >= block_size]


def _contiguous_lost_spans(blocks: list[str], matched_flags: list[bool], max_spans: int = 20, max_span_len: int = 4000) -> list[str]:
    """Merge runs of adjacent unmatched blocks back into contiguous source
    text. Blocks are consecutive tiles of the same string, so a run of
    unmatched ones is a real, readable region of A's output that never
    reached B -- unlike the tiles themselves."""
    spans: list[str] = []
    current: list[str] = []
    for block, matched in zip(blocks, matched_flags):
        if matched:
            if current:
                spans.append("".join(current)[:max_span_len])
                current = []
        else:
            current.append(block)
    if current:
        spans.append("".join(current)[:max_span_len])
    return spans[:max_spans]


def match_text(
    a: Event,
    b: Event,
    background: BackgroundIndex,
    min_block_size: int = 20,
    similarity_threshold: float = 0.5,
) -> Handoff | None:
    """Exact-substring fast path, then exact-block-containment fallback: A's
    (background-stripped) output is tiled into fixed-size blocks, and the
    fraction of those blocks that appear verbatim as a substring of B's
    (background-stripped) input must meet similarity_threshold (spec 4.2
    point 3, Week 1's block-diff methodology). Every carried-content example
    found in Corpus v1 so far (the architect->file_generator broadcast) is a
    byte-for-byte copy, so exact block containment -- not fuzzy similarity --
    is what actually fires on real data. Near-duplicate/paraphrased-block
    matching (MinHash n-gram similarity) is deliberately NOT wired in here:
    no paraphrased handoff has been observed in Corpus v1 yet, so there is
    nothing to validate a fuzzy matcher against. See
    perpetrator.extraction.text_fuzzy (optional `fuzzy` extra) for that
    capability -- kept available but unwired until real paraphrase data
    justifies it."""
    a_text = background.strip_background(_matchable_text(a.outputs))
    b_variable = background.strip_background(_matchable_text(b.inputs))
    truncated_involved = a.outputs.truncated_at_capture or b.inputs.truncated_at_capture

    if len(a_text) < min_block_size or not b_variable:
        return None

    if a_text in b_variable:
        return Handoff(
            from_event_id=a.id,
            to_event_id=b.id,
            carried_content=a_text[:2000],
            mode="text",
            confidence=0.9,
            loss_report=LossReport(fraction_transferred=1.0, truncated_at_capture_involved=truncated_involved),
        )

    a_blocks = _ngram_blocks(a_text, min_block_size)
    if not a_blocks:
        return None

    matched_flags = [blk in b_variable for blk in a_blocks]
    matched_blocks = [blk for blk, matched in zip(a_blocks, matched_flags) if matched]
    fraction = len(matched_blocks) / len(a_blocks)
    if fraction < similarity_threshold:
        return None

    confidence = min(0.85, 0.3 + 0.55 * fraction)

    return Handoff(
        from_event_id=a.id,
        to_event_id=b.id,
        carried_content=" ".join(matched_blocks)[:2000],
        mode="text",
        confidence=confidence,
        loss_report=LossReport(
            fraction_transferred=fraction,
            lost_spans=_contiguous_lost_spans(a_blocks, matched_flags),
            truncated_at_capture_involved=truncated_involved,
        ),
    )
