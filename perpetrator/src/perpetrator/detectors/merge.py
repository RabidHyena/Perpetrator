from __future__ import annotations

from dataclasses import dataclass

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
    # Evidence (pydantic BaseModel, not frozen/hashable) is deduped on its
    # (event_id, quote, field) content -- same dict.fromkeys "preserve first
    # occurrence, stable order" idiom used for failure_types/detectors above,
    # keyed manually since Evidence itself can't be a dict key.
    evidence_by_key = {(e.event_id, e.quote, e.field): e for h in group for e in h.evidence}
    evidence = list(evidence_by_key.values())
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


@dataclass
class MergeResult:
    """Split, not a single pile -- because confidence means something
    different for each detector (spec 4.5, Task 10 finding). loop_findings
    is genuinely ranked: D1's confidence is a deterministic causal-strength
    signal. corruption_candidates is an unranked SET: five separate
    discriminators (hop-distance, path composition, Jaccard-merge +
    confidence rank, fraction_transferred rank, leave-one-out baseline
    anomaly) were each measured and each failed to make D2's confidence
    order candidates by actual causal likelihood -- see
    PERPETRATOR_SPEC.md 4.5. A single global confidence-descending sort
    across both would silently present corruption_candidates as ranked by
    cause when they are not; that false hierarchy is exactly what a
    consumer (e.g. `perp analyze`'s printed list) would otherwise read as
    truth, so the split exists at the data-structure level, not just in a
    docstring the consumer never reads."""

    loop_findings: list[RootCauseHypothesis]
    corruption_candidates: list[RootCauseHypothesis]


def merge_hypotheses(
    hypotheses: list[RootCauseHypothesis],
    jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
) -> MergeResult:
    """Spec 4.6: dedup overlapping hypotheses by Jaccard similarity of their
    event chains, keeping both failure_types on merge (a loop containing a
    corruption is the canonical case -- both detectors are right, spec
    4.6's own example; not yet observed on Corpus v1 -- 0/14 traces produce
    a mixed group, see merge-tiebreakers-debt.md). Membership in
    loop_findings and corruption_candidates is checked independently, NOT
    as a mutually-exclusive partition: a merged group carrying a "loop"
    component goes into loop_findings (ranked -- D1's deterministic
    anchor), and a merged group carrying a "context_corruption" component
    ALSO goes into corruption_candidates (unranked), even if it's the same
    merged group appearing in both. A mutually-exclusive split would let a
    loop+corruption merge silently swallow the corruption candidate into
    loop_findings, making it invisible as a candidate -- exactly the kind
    of hidden-candidate bug this split exists to prevent (verified with a
    synthetic mixed-group test; see test_merge.py). Specificity of
    failure_type and root-of-chain proximity to trace start (spec 4.6's
    other two loop_findings tie-breakers) are NOT implemented -- this is
    TRACKED DEBT, not a closed design decision (see
    research/week4/merge-tiebreakers-debt.md): Corpus v1 never produces two
    same-confidence loop_findings simultaneously, so there's nothing to
    validate a tie-breaker against yet. Revisit when Corpus v2 (Week 5,
    30+ traces) can produce a real tie."""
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

    loop_findings = [h for h in merged if "loop" in h.failure_type.split("+")]
    corruption_candidates = [h for h in merged if "context_corruption" in h.failure_type.split("+")]
    loop_findings.sort(key=lambda h: h.confidence, reverse=True)
    return MergeResult(loop_findings=loop_findings, corruption_candidates=corruption_candidates)
