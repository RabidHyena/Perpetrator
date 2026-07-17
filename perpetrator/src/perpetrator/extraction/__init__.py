from __future__ import annotations

from perpetrator.models import Event, Handoff
from perpetrator.suppression import find_background
from perpetrator.extraction.pruning import prune_candidates
from perpetrator.extraction.structured import match_structured
from perpetrator.extraction.text import match_text

__all__ = ["extract_handoffs", "prune_candidates"]


def extract_handoffs(
    events: list[Event],
    depth_window: int = 10,
    shingle_size: int = 20,
    min_event_count: int = 3,
    text_min_block_size: int = 20,
    text_similarity_threshold: float = 0.5,
) -> list[Handoff]:
    """Public Extraction entrypoint (spec 4.2): background subtraction, then
    candidate pruning, then structured-mode matching with a text-mode
    fallback for each pruned pair."""
    background = find_background(events, shingle_size=shingle_size, min_event_count=min_event_count)
    pairs = prune_candidates(events, depth_window=depth_window)

    handoffs: list[Handoff] = []
    for a, b in pairs:
        handoff = match_structured(a, b, background, recipient_index=b.transfer.dispatch_index)
        if handoff is None:
            handoff = match_text(a, b, background, min_block_size=text_min_block_size, similarity_threshold=text_similarity_threshold)
        if handoff is not None:
            handoffs.append(handoff)
    return handoffs
