from __future__ import annotations

from collections import defaultdict

from perpetrator.models import Event


def prune_candidates(events: list[Event], depth_window: int = 10) -> list[tuple[Event, Event]]:
    """For each event B, pair it with up to depth_window events A that
    (a) share B's trace_id, (b) ended at or before B started, ordered by
    most-recently-ended first (spec 4.2 point 1)."""
    by_trace: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        by_trace[e.trace_id].append(e)

    pairs: list[tuple[Event, Event]] = []
    for trace_events in by_trace.values():
        trace_events_sorted = sorted(trace_events, key=lambda e: e.t_start)
        for b in trace_events_sorted:
            candidates = [a for a in trace_events_sorted if a.id != b.id and a.t_end <= b.t_start]
            candidates.sort(key=lambda a: a.t_end, reverse=True)
            for a in candidates[:depth_window]:
                pairs.append((a, b))
    return pairs
