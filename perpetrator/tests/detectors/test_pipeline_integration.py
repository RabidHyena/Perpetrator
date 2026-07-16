from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.adapters import apply_outcome_policy, apply_control_transfer_policy, apply_dispatch_index_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.adapters.langgraph import langgraph_control_transfer_policy, langgraph_dispatch_index_policy
from perpetrator.detectors import LoopDetector, ContextCorruptionDetector, merge_hypotheses

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def test_full_pipeline_runs_end_to_end_on_a_loop_trace():
    result = parse_trace_file(CORPUS / "week2-run-8-expense.json")
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    events = apply_control_transfer_policy(events, langgraph_control_transfer_policy)
    events = apply_dispatch_index_policy(events, langgraph_dispatch_index_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)

    raw_hypotheses = LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph)
    merged = merge_hypotheses(raw_hypotheses)

    all_hyps = merged.loop_findings + merged.corruption_candidates
    assert all_hyps, "expected at least the known loop hit on week2-run-8-expense.json"
    for h in all_hyps:
        assert 0.0 <= h.confidence <= 1.0
        assert h.evidence, "every hypothesis must carry evidence (spec 3.4: evidence обязателен)"
        for e in h.evidence:
            assert e.event_id in graph.events_by_id, "every piece of evidence must address a real event"


def test_full_pipeline_runs_end_to_end_on_the_killer_demo_trace():
    # week2-fix-4-wordcount-inject.json -- with the outcome adapter applied,
    # this should now produce at least one context_corruption hypothesis
    # (Task 10), and D1 also fires on it (Task 8's known N=2 hit)
    result = parse_trace_file(CORPUS / "week2-fix-4-wordcount-inject.json")
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    events = apply_control_transfer_policy(events, langgraph_control_transfer_policy)
    events = apply_dispatch_index_policy(events, langgraph_dispatch_index_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)

    raw_hypotheses = LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph)
    merged = merge_hypotheses(raw_hypotheses)

    all_hyps = merged.loop_findings + merged.corruption_candidates
    failure_types = {ft for h in all_hyps for ft in h.failure_type.split("+")}
    assert "context_corruption" in failure_types, "expected the killer demo to produce a context_corruption hypothesis end to end"


def test_full_pipeline_runs_end_to_end_on_a_clean_run_without_crashing():
    # week2-run-1-todo.json is a stub-qa-pass clean run -- not a "normal
    # baseline" per spec 6's documented gap, but it must not crash either detector
    result = parse_trace_file(CORPUS / "week2-run-1-todo.json")
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    events = apply_control_transfer_policy(events, langgraph_control_transfer_policy)
    events = apply_dispatch_index_policy(events, langgraph_dispatch_index_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)

    raw_hypotheses = LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph)
    merged = merge_hypotheses(raw_hypotheses)
    # no crash is the assertion; hits/misses aren't claimed either way
    assert isinstance(merged.loop_findings, list)
    assert isinstance(merged.corruption_candidates, list)
