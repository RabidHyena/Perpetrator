from __future__ import annotations

from perpetrator.models import RootCauseHypothesis

DEFAULT_JACCARD_THRESHOLD = 0.5


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _merge_group(group: list[RootCauseHypothesis]) -> RootCauseHypothesis:
    if len(group) == 1:
        return group[0]
    all_chain_events: list[str] = []
    seen = set()
    for h in group:
        for event_id in h.chain:
            if event_id not in seen:
                seen.add(event_id)
                all_chain_events.append(event_id)
    failure_types = "+".join(dict.fromkeys(h.failure_type for h in group))  # stable order, dedup
    best = max(group, key=lambda h: h.confidence)
    evidence = [e for h in group for e in h.evidence]
    detectors = "+".join(dict.fromkeys(h.detector for h in group))
    narrative = " | ".join(h.narrative for h in group)
    return RootCauseHypothesis(
        chain=all_chain_events,
        failure_type=failure_types,
        confidence=best.confidence,
        narrative=narrative,
        evidence=evidence,
        detector=detectors,
    )


def merge_hypotheses(
    hypotheses: list[RootCauseHypothesis],
    jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
) -> list[RootCauseHypothesis]:
    """Spec 4.6: dedup overlapping hypotheses by Jaccard similarity of their
    event chains, keeping both failure_types on merge (a loop containing a
    corruption is the canonical case -- both detectors are right, spec
    4.6's own example); then rank by confidence descending. Specificity of
    failure_type and root-of-chain proximity to trace start (spec 4.6's
    other two ranking factors) are NOT implemented -- this is TRACKED DEBT,
    not a closed design decision (see research/week4/merge-tiebreakers-debt.md):
    Corpus v1 never produces two same-confidence hypotheses simultaneously,
    so there's nothing to validate a tie-breaker against yet. Revisit when
    Corpus v2 (Week 5, 30+ traces) can produce a real tie."""
    remaining = list(hypotheses)
    merged: list[RootCauseHypothesis] = []

    while remaining:
        current = remaining.pop(0)
        group = [current]
        still_remaining = []
        for other in remaining:
            if _jaccard(current.chain, other.chain) > jaccard_threshold:
                group.append(other)
            else:
                still_remaining.append(other)
        remaining = still_remaining
        merged.append(_merge_group(group))

    merged.sort(key=lambda h: h.confidence, reverse=True)
    return merged
