from __future__ import annotations

import networkx as nx

from perpetrator.extraction import extract_handoffs
from perpetrator.graph import CausalGraph, path_confidence
from perpetrator.models import Event, Evidence, RootCauseHypothesis

DEFAULT_LOSS_THRESHOLD = 0.5
DEFAULT_WEAK_MATCH_THRESHOLD = 0.15
MAX_CORRUPTION_CONFIDENCE = 0.9


def _is_failure(event: Event) -> bool:
    """status != 'ok' (LLM/API-level, spec 3.1) OR outcome == 'failure'
    (business-level -- populated only if the caller applied an outcome
    policy via perpetrator.adapters, spec 3.1/4.5 amendment, plan's Point 1).
    D2 never computes outcome itself."""
    return event.status != "ok" or event.outcome == "failure"


def _find_downstream_failure(graph: CausalGraph, from_event_id: str) -> Event | None:
    """First failing Event reachable from from_event_id, earliest by t_start."""
    if from_event_id not in graph.graph:
        return None
    descendants = nx.descendants(graph.graph, from_event_id)
    failures = [graph.events_by_id[node_id] for node_id in descendants if _is_failure(graph.events_by_id[node_id])]
    if not failures:
        return None
    return min(failures, key=lambda e: e.t_start)


class ContextCorruptionDetector:
    """D2 (spec 4.5): a deterministic CANDIDATE GENERATOR, not a root-cause
    verdict. It narrows the full trace down to the small set of lossy
    handoffs (more than loss_threshold of source content lost, or specific
    structured fields lost) that causally reach a downstream failure -- it
    does NOT rank or select "the" cause among the candidates it returns.
    Precise causal attribution among candidates requires semantic judgment
    (what was actually addressed to the recipient, and whether its loss
    mattered to the failure), which is out of scope for this deterministic
    layer and left to a future --deep LLM-judge feature (spec 3.3).

    This redefinition is a measured conclusion, not a design preference:
    five separate discriminators (hop-distance, temporal-edge path
    composition, Jaccard-merge + confidence ranking, fraction_transferred
    ranking, and a leave-one-out baseline-anomaly sweep across all 32
    agent-pair types in Corpus v1) were each tried and each failed to
    cleanly separate the one genuine injected corruption from the ~24-30
    other real, non-corrupting lossy handoffs D2 also legitimately finds on
    the killer-demo trace. See research/week4/context-corruption-calibration.md
    for the full investigation and PERPETRATOR_SPEC.md 4.5 for the exact
    numbers.

    Runs its OWN internal extract_handoffs pass
    at weak_match_threshold, separate from whatever data_flow edges already
    exist in the graph -- Extraction's shipped default (0.5, spec/Week 3
    measured baseline) silently drops handoffs this lossy entirely (measured
    directly: the spec's own SA->Architect truncation demo scores 0.283,
    below 0.5), so there would otherwise be nothing here to examine. The
    corruption->failure path's confidence goes through path_confidence()
    (Task 4) -- a path connecting the two ONLY via temporal edges does not
    fire at all (spec 3.3, plan's Point 4), not at a low confidence."""

    name = "context_corruption"

    def __init__(self, loss_threshold: float = DEFAULT_LOSS_THRESHOLD, weak_match_threshold: float = DEFAULT_WEAK_MATCH_THRESHOLD):
        self.loss_threshold = loss_threshold
        self.weak_match_threshold = weak_match_threshold

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]:
        events = list(graph.events_by_id.values())
        weak_handoffs = extract_handoffs(events, text_similarity_threshold=self.weak_match_threshold)

        hypotheses: list[RootCauseHypothesis] = []
        for h in weak_handoffs:
            if h.loss_report.truncated_at_capture_involved:
                continue
            lossy = h.loss_report.fraction_transferred < self.loss_threshold or bool(h.loss_report.lost_fields)
            if not lossy:
                continue
            if h.to_event_id not in graph.graph:
                continue

            failure = _find_downstream_failure(graph, h.to_event_id)
            if failure is None:
                continue

            path = nx.shortest_path(graph.graph, h.to_event_id, failure.id)
            chain_confidence = path_confidence(graph, path)
            if chain_confidence is None:
                continue  # only a temporal-only path connects source to failure -- not a claim (spec 3.3)

            chain = [h.from_event_id] + path
            confidence = min(MAX_CORRUPTION_CONFIDENCE, h.confidence, chain_confidence)

            lost_note = f" (lost fields: {', '.join(h.loss_report.lost_fields[:5])})" if h.loss_report.lost_fields else ""
            failure_signal = "status" if failure.status != "ok" else "outcome"
            narrative = (
                f"Handoff {h.from_event_id} -> {h.to_event_id} transferred only "
                f"{h.loss_report.fraction_transferred:.0%} of the source event's content{lost_note}; "
                f"a downstream failure (event {failure.id}, {failure_signal}-signaled) was reached "
                "from this handoff via the causal graph."
            )
            hypotheses.append(RootCauseHypothesis(
                chain=chain,
                failure_type="context_corruption",
                confidence=confidence,
                narrative=narrative,
                evidence=[
                    Evidence(event_id=h.from_event_id, quote=h.carried_content[:300], field="outputs"),
                    Evidence(event_id=failure.id, quote=f"status={failure.status} outcome={failure.outcome}", field=failure_signal),
                ],
                detector=self.name,
            ))
        return hypotheses
