from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from perpetrator.models import Event

DEFAULT_SUPPRESSIBLE_ROLES: tuple[str, ...] = ("system",)


@dataclass
class BackgroundIndex:
    background_shingles: set[str] = field(default_factory=set)
    shingle_size: int = 20
    roles: tuple[str, ...] = DEFAULT_SUPPRESSIBLE_ROLES
    # Memo for strip_background, which is pure in (self, text) -- an index is
    # never mutated after find_background builds it. Extraction pairs each
    # event with up to depth_window predecessors (extraction/pruning.py), so
    # the same payload text is stripped ~depth_window times per index, over a
    # per-character Python scan. Excluded from __eq__/__repr__ so two indexes
    # with the same shingles stay equal regardless of what each has cached.
    _stripped: dict[str, str] = field(default_factory=dict, compare=False, repr=False)

    def is_background_block(self, shingle: str) -> bool:
        return shingle in self.background_shingles

    def strip_background(self, text: str) -> str:
        """Mark every character position touched by any background-classified
        shingle window, then return only the uncovered positions -- the
        remaining 'variable part' of text. Phase-independent: it doesn't
        matter where in `text` a background shingle starts.

        `text` itself carries no role information (callers may pass a flat
        string spanning multiple messages/roles) -- but that's fine: because
        `background_shingles` is only ever populated from role-scoped
        (default: "system") message content (see find_background), applying
        this to ANY text only ever removes content that is provably
        boilerplate by its role of origin. It never removes text that only
        ever appeared in a non-suppressible role (e.g. a broadcast handoff
        payload living in "user" messages), because such text's shingles
        were never added to the background set in the first place."""
        cached = self._stripped.get(text)
        if cached is not None:
            return cached
        covered = [False] * len(text)
        for i in range(0, len(text) - self.shingle_size + 1):
            shingle = text[i : i + self.shingle_size]
            if shingle in self.background_shingles:
                for j in range(i, i + self.shingle_size):
                    covered[j] = True
        stripped = "".join(ch for ch, is_covered in zip(text, covered) if not is_covered)
        self._stripped[text] = stripped
        return stripped


def find_background(
    events: list[Event],
    shingle_size: int = 20,
    min_event_count: int = 3,
    roles: tuple[str, ...] = DEFAULT_SUPPRESSIBLE_ROLES,
) -> BackgroundIndex:
    """Sliding-window shingles (spec 4.3's IDF-like mechanism), NOT a fixed
    grid -- a fixed grid is phase-dependent and misses shared text preceded
    by a variable-length prefix. A shingle appearing in at least
    min_event_count DISTINCT events is background -- but only shingles drawn
    from messages whose role is in `roles` are ever candidates.

    `roles` restricts which PayloadMessage.role values CONTRIBUTE shingles to
    the background definition (default: only "system"). This is not a
    threshold-tuning knob -- it encodes a structural distinction a frequency
    count alone cannot make: a broadcast handoff payload sent identically to
    N fan-out siblings (the real signal Extraction, spec 4.2, must detect)
    and genuine fixed template/instructional text (spec 4.3's background --
    noise) produce the IDENTICAL statistical signature (same text in >=
    min_event_count distinct events), since a fan-out repeats its payload
    exactly as many times as its sibling count. No count threshold can
    separate them; they are the same signal by construction. Verified
    against Project NoOB's source: every SystemMessage is built from a fixed
    template, never literal interpolation of per-run content -- all real
    handoff content flows through HumanMessage only. This default is
    NoOB-derived, not assumed universal -- a future non-NoOB framework whose
    broadcast payload doesn't live exclusively in non-system roles would
    need a different `roles` value from its caller, which is exactly why
    this is a parameter and not a hardcoded constant."""
    shingle_to_events: dict[str, set[str]] = defaultdict(set)
    for event in events:
        text = "".join(
            m.content
            for payload in (event.inputs, event.outputs)
            for m in payload.messages
            if m.role in roles
        )
        seen_in_this_event: set[str] = set()
        for i in range(0, len(text) - shingle_size + 1):
            seen_in_this_event.add(text[i : i + shingle_size])
        for shingle in seen_in_this_event:
            shingle_to_events[shingle].add(event.id)

    background = {s for s, event_ids in shingle_to_events.items() if len(event_ids) >= min_event_count}
    return BackgroundIndex(background_shingles=background, shingle_size=shingle_size, roles=roles)
