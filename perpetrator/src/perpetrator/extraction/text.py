from __future__ import annotations

from perpetrator.models import Event, Handoff, LossReport
from perpetrator.suppression import BackgroundIndex


def _ngram_blocks(text: str, block_size: int) -> list[str]:
    return [text[i : i + block_size] for i in range(0, len(text), block_size) if len(text[i : i + block_size]) >= block_size]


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
    a_text = background.strip_background(a.outputs.flat_text())
    b_variable = background.strip_background(b.inputs.flat_text())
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

    matched_blocks = [blk for blk in a_blocks if blk in b_variable]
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
        loss_report=LossReport(fraction_transferred=fraction, truncated_at_capture_involved=truncated_involved),
    )
