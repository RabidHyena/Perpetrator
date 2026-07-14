from __future__ import annotations

from datasketch import MinHash

from perpetrator.models import Event, Handoff, LossReport
from perpetrator.suppression import BackgroundIndex

MINHASH_SEED = 42
_NUM_PERM = 128


def _ngram_blocks(text: str, block_size: int) -> list[str]:
    return [text[i : i + block_size] for i in range(0, len(text), block_size) if len(text[i : i + block_size]) >= block_size]


def _minhash(block: str) -> MinHash:
    m = MinHash(num_perm=_NUM_PERM, seed=MINHASH_SEED)
    for i in range(len(block) - 2):
        m.update(block[i : i + 3].encode("utf-8"))
    return m


def _best_similarity(block: str, candidates: list[str]) -> float:
    if not candidates:
        return 0.0
    block_mh = _minhash(block)
    best = 0.0
    for cand in candidates:
        sim = block_mh.jaccard(_minhash(cand))
        best = max(best, sim)
    return best


def match_text(
    a: Event,
    b: Event,
    background: BackgroundIndex,
    min_block_size: int = 20,
    similarity_threshold: float = 0.5,
) -> Handoff | None:
    """Exact-substring fast path, then MinHash n-gram near-duplicate matching
    on fixed-size blocks of A's (background-stripped) output against B's
    (background-stripped) input (spec 4.2 point 3)."""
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
    b_blocks = _ngram_blocks(b_variable, min_block_size)
    if not a_blocks:
        return None

    matched_blocks = [blk for blk in a_blocks if _best_similarity(blk, b_blocks) >= similarity_threshold]
    if not matched_blocks:
        return None

    fraction = len(matched_blocks) / len(a_blocks)
    confidence = min(0.85, 0.3 + 0.55 * fraction)

    return Handoff(
        from_event_id=a.id,
        to_event_id=b.id,
        carried_content=" ".join(matched_blocks)[:2000],
        mode="text",
        confidence=confidence,
        loss_report=LossReport(fraction_transferred=fraction, truncated_at_capture_involved=truncated_involved),
    )
