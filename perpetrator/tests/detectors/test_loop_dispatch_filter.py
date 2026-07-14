from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.loop import LoopDetector
from perpetrator.adapters import apply_control_transfer_policy
from perpetrator.adapters.langgraph import langgraph_control_transfer_policy

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def _detect_with_policy(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    events = apply_control_transfer_policy(result.events, langgraph_control_transfer_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)
    return LoopDetector().detect(graph)


def _detect_without_policy(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    handoffs = extract_handoffs(result.events)
    graph = build_graph(result.events, handoffs)
    return LoopDetector().detect(graph)


def test_pure_fan_out_trace_no_longer_false_positives_once_policy_applied():
    # week2-run-2-bookmarks.json: 10-file file_generator fan-out, no genuine
    # repeats -- previously incorrectly fired on file_generator (spec 4.5).
    hyps = _detect_with_policy("week2-run-2-bookmarks.json")
    assert hyps == []


def test_genuine_repeat_trace_still_fires_once_policy_applied():
    # week2-run-3-wordcount.json: genuine qa/code_fixer cycle-back repeats --
    # the dispatch filter must not lose these.
    hyps = _detect_with_policy("week2-run-3-wordcount.json")
    assert hyps, "expected the genuine qa/code_fixer repeat to still be found"


def test_genuine_repeat_trace_unchanged_when_no_policy_applied():
    # Backward compatibility: without any control_transfer policy applied,
    # control_transfer stays None everywhere, so the new filter excludes
    # nothing -- output must be identical to Task 7/8's established behavior.
    hyps = _detect_without_policy("week2-run-3-wordcount.json")
    assert hyps, "expected the genuine qa/code_fixer repeat to still be found without any policy applied"
