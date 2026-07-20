from __future__ import annotations

import re

import networkx as nx

from perpetrator.extraction import extract_handoffs
from perpetrator.graph import CausalGraph, path_confidence
from perpetrator.models import Event, Evidence, RootCauseHypothesis

DEFAULT_LOSS_THRESHOLD = 0.5
DEFAULT_WEAK_MATCH_THRESHOLD = 0.15
MAX_CORRUPTION_CONFIDENCE = 0.9

_FENCE_RE = re.compile(r"```[a-zA-Z]*\n?|```")
_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*[^>]*>")


def _is_pure_markup(span: str) -> bool:
    """True if, after stripping code-fence markers and HTML/XML tags, fewer
    than 4 alphabetic characters remain -- syntax with no identifiable
    content, distinguished from short-but-real fragments (a comment, a
    function name, an import target) which retain >=4 letters. Derived from
    a full-content review of 8 lost_spans candidates that looked
    boilerplate-ish in the measurement script's truncated 3-line preview
    (research/week5/candidacy-extension-output.txt): only 1 of those 8 was
    actually pure markup once the full, untruncated lost_spans were read --
    the other 7 carried a real (if short) identifier fragment or had
    substantial content elsewhere in the same candidate's span list. This
    rule, derived from that 8-candidate sample, was then validated against
    the COMPLETE set of 212 corpus-wide introduced candidates (not just the
    sample it was derived from): it excludes exactly 1 of 212, and both
    reference genuine candidates used throughout this gate's write-up (the
    jobqueue dashboard-SLA pair and the bookmarks Search-by-Content pair)
    survive it. See research/week5/task3-candidacy-extension-gate.md for the
    full derivation and validation numbers."""
    stripped = _TAG_RE.sub("", _FENCE_RE.sub("", span))
    return sum(1 for c in stripped if c.isalpha()) < 4


def _is_failure(event: Event) -> bool:
    """status != 'ok' (LLM/API-level, spec 3.1) OR outcome == 'failure'
    (business-level -- populated only if the caller applied an outcome
    policy via perpetrator.adapters, spec 3.1/4.5 amendment, plan's Point 1).
    D2 never computes outcome itself."""
    return event.status != "ok" or event.outcome == "failure"


def _find_downstream_failure(graph: CausalGraph, from_event_id: str) -> Event | None:
    """First failing Event reachable from from_event_id -- INCLUSIVE of
    from_event_id itself, earliest by t_start. Self-inclusive because a
    handoff's recipient can itself be the failing event with no further hop
    (spec 3.3/4.5): the addressed-injection substrate's checker receives
    corrupted context and fails on it directly. Corpus v1's own candidates
    never hit this case (every corruption source's recipient there has a
    distinct, later failure downstream), which is why this was dormant."""
    if from_event_id not in graph.graph:
        return None
    candidates = {from_event_id} | nx.descendants(graph.graph, from_event_id)
    failures = [graph.events_by_id[node_id] for node_id in candidates if _is_failure(graph.events_by_id[node_id])]
    if not failures:
        return None
    return min(failures, key=lambda e: e.t_start)


class ContextCorruptionDetector:
    """D2 (spec 4.5): a deterministic CANDIDATE GENERATOR, not a root-cause
    verdict. It narrows the full trace down to the small set of lossy
    handoffs (more than loss_threshold of source content lost, or specific
    structured fields or spans lost) that causally reach a downstream
    failure -- it does NOT rank or select "the" cause among the candidates
    it returns. Precise causal attribution among candidates requires
    semantic judgment (what was actually addressed to the recipient, and
    whether its loss mattered to the failure), which is out of scope for
    this deterministic layer and left to the opt-in --deep LLM judge
    (spec 3.3, perpetrator/deep/). D2 never reaches into it -- the judge
    consumes D2's output, not the other way round.

    The lost_fields/lost_spans exemption from loss_threshold is deliberate:
    a single lost fact is significant because it was lost, not because of
    what fraction of the total content it represents (величина порчи
    семантична, не лексический процент). lost_spans is text-mode's
    equivalent of structured mode's lost_fields -- both grant candidacy on
    their own regardless of fraction_transferred.

    lost_spans is narrowed by _is_pure_markup before it can grant candidacy:
    a lost span that is nothing but code-fence/HTML-tag syntax (no >=4-letter
    content once that syntax is stripped) is excluded, because lost_spans
    (Extraction, Task 3.2) reports ground truth on what text failed to
    transfer -- including syntax fragments with no semantic payload -- and
    D2's job is to judge which of those are significant, not to re-report
    them all. lost_fields is NOT narrowed the same way: a structured field
    name is inherently identifying (there is no "pure markup" reading of a
    missing JSON key), so the exemption there is unconditional. Measured on
    Corpus v1 (research/week5/task3-candidacy-extension-gate.md): this
    narrowing removes exactly 1 of 212 candidates that bool(lost_spans)
    alone would have introduced, and both reference genuine candidates used
    throughout that gate (the jobqueue dashboard-SLA pair, the bookmarks
    Search-by-Content pair) survive it.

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
            lossy = (
                h.loss_report.fraction_transferred < self.loss_threshold
                or bool(h.loss_report.lost_fields)
                or any(not _is_pure_markup(s) for s in h.loss_report.lost_spans)
            )
            if not lossy:
                continue
            if h.to_event_id not in graph.graph:
                continue

            failure = _find_downstream_failure(graph, h.to_event_id)
            if failure is None:
                continue

            path = nx.shortest_path(graph.graph, h.to_event_id, failure.id)
            if failure.id == h.to_event_id:
                # The recipient IS the failure: zero hops, the strongest
                # possible causal link -- no intermediate edge's uncertainty
                # to bottleneck through via path_confidence (which is
                # edge-based and structurally undefined for a single-node
                # path). The handoff's own confidence carries directly,
                # capped the same way every candidate's confidence is.
                chain_confidence = MAX_CORRUPTION_CONFIDENCE
            else:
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
            lost_material = "; ".join(h.loss_report.lost_fields + h.loss_report.lost_spans)
            evidence = [
                Evidence(event_id=h.from_event_id, quote=h.carried_content[:300], field="outputs"),
                Evidence(event_id=failure.id, quote=f"status={failure.status} outcome={failure.outcome}", field=failure_signal),
            ]
            if lost_material:
                # D2 accuses a LOSS; evidence showing only what transferred cannot
                # substantiate that accusation (spec 3.4). This is also the exact
                # material the --deep judge (spec 3.3) reasons over -- it compares
                # the semantics of what was lost against what downstream failed on,
                # so it must be carried on the hypothesis, not re-derived.
                evidence.append(Evidence(event_id=h.from_event_id, quote=lost_material[:2000], field="lost_content"))

            hypotheses.append(RootCauseHypothesis(
                chain=chain,
                failure_type="context_corruption",
                confidence=confidence,
                narrative=narrative,
                evidence=evidence,
                detector=self.name,
            ))
        return hypotheses
