"""Task 3.3 hard gate: does extending D2's candidacy predicate to also fire
on bool(lost_spans) -- mirroring the existing bool(lost_fields) exemption --
introduce NEW corruption candidates on Corpus v1 traces where none existed
before, and are they genuine loss or noise?

Runs BOTH predicates (old: fraction<threshold or lost_fields; new: + lost_spans)
against all 14 Corpus v1 traces and reports the diff per trace, plus the
lost_spans content of every newly-introduced candidate for eye review.
"""
from __future__ import annotations

from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors.context_corruption import ContextCorruptionDetector
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.models import Event

CORPUS = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus"


class _OldPredicateDetector(ContextCorruptionDetector):
    """Same detect() logic, old candidacy predicate (no lost_spans OR-clause) --
    a frozen copy of pre-Task-3.3 behavior for the diff, not a production class."""

    def detect(self, graph):
        import networkx as nx
        from perpetrator.detectors.context_corruption import _find_downstream_failure
        from perpetrator.graph import path_confidence
        from perpetrator.models import Evidence, RootCauseHypothesis

        events = list(graph.events_by_id.values())
        weak_handoffs = extract_handoffs(events, text_similarity_threshold=self.weak_match_threshold)
        hypotheses = []
        for h in weak_handoffs:
            if h.loss_report.truncated_at_capture_involved:
                continue
            lossy = h.loss_report.fraction_transferred < self.loss_threshold or bool(h.loss_report.lost_fields)
            if not lossy or h.to_event_id not in graph.graph:
                continue
            failure = _find_downstream_failure(graph, h.to_event_id)
            if failure is None:
                continue
            path = nx.shortest_path(graph.graph, h.to_event_id, failure.id)
            chain_confidence = path_confidence(graph, path)
            if chain_confidence is None:
                continue
            hypotheses.append((h.from_event_id, h.to_event_id, h.loss_report.lost_spans))
        return hypotheses


def _candidate_pairs(graph, threshold) -> set[tuple[str, str]]:
    det = ContextCorruptionDetector(loss_threshold=threshold)
    return {tuple(h.chain[:2]) for h in det.detect(graph)}


def main() -> None:
    for trace in sorted(CORPUS.glob("week2-*.json")):
        events = parse_trace_file(trace).events
        events = apply_outcome_policy(events, noob_outcome_policy)
        events = apply_transfer_policy(events, langgraph_transfer_policy)
        graph = build_graph(events, extract_handoffs(events))

        new_pairs = _candidate_pairs(graph, ContextCorruptionDetector().loss_threshold)
        old_det = _OldPredicateDetector()
        old_pairs = {(fid, tid) for fid, tid, _ in old_det.detect(graph)}
        # NOTE: lost_spans for an INTRODUCED pair cannot come from old_det's own
        # output -- old_det, by construction, never returns a pair that wasn't
        # already an old-predicate candidate, so introduced pairs (new_pairs -
        # old_pairs) are guaranteed absent from old_det's results. Pull
        # lost_spans instead from the raw weak_handoffs extraction pass, which
        # has every handoff (candidate or not) at the same weak_match_threshold
        # both detectors use.
        all_handoffs = extract_handoffs(
            list(graph.events_by_id.values()),
            text_similarity_threshold=ContextCorruptionDetector().weak_match_threshold,
        )
        by_pair_spans = {(h.from_event_id, h.to_event_id): h.loss_report.lost_spans for h in all_handoffs}

        introduced = new_pairs - old_pairs
        print(f"{trace.name}: old={len(old_pairs)} new={len(new_pairs)} introduced={len(introduced)}")
        for pair in introduced:
            spans = by_pair_spans.get(pair, [])
            for s in spans[:3]:
                print(f"    INTRODUCED {pair}: {s[:200]!r}")


if __name__ == "__main__":
    main()
