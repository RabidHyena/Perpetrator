from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from perpetrator.models import Event


@dataclass
class BackgroundIndex:
    background_shingles: set[str] = field(default_factory=set)
    shingle_size: int = 20

    def is_background_block(self, shingle: str) -> bool:
        return shingle in self.background_shingles

    def strip_background(self, text: str) -> str:
        """Mark every character position touched by any background-classified
        shingle window, then return only the uncovered positions -- the
        remaining 'variable part' of text. Phase-independent: it doesn't
        matter where in `text` a background shingle starts."""
        covered = [False] * len(text)
        for i in range(0, len(text) - self.shingle_size + 1):
            shingle = text[i : i + self.shingle_size]
            if shingle in self.background_shingles:
                for j in range(i, i + self.shingle_size):
                    covered[j] = True
        return "".join(ch for ch, is_covered in zip(text, covered) if not is_covered)


def find_background(events: list[Event], shingle_size: int = 20, min_event_count: int = 3) -> BackgroundIndex:
    """Sliding-window shingles (spec 4.3's IDF-like mechanism), NOT a fixed
    grid -- a fixed grid is phase-dependent and misses shared text preceded
    by a variable-length prefix (see this task's design note). A shingle
    appearing in at least min_event_count DISTINCT events is background."""
    shingle_to_events: dict[str, set[str]] = defaultdict(set)
    for event in events:
        text = event.inputs.flat_text() + event.outputs.flat_text()
        seen_in_this_event: set[str] = set()
        for i in range(0, len(text) - shingle_size + 1):
            seen_in_this_event.add(text[i : i + shingle_size])
        for shingle in seen_in_this_event:
            shingle_to_events[shingle].add(event.id)

    background = {s for s, event_ids in shingle_to_events.items() if len(event_ids) >= min_event_count}
    return BackgroundIndex(background_shingles=background, shingle_size=shingle_size)
