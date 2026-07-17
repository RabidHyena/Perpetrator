from datetime import datetime, timedelta, timezone
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.loop import LoopDetector
from perpetrator.models import Event, EventKind, Payload, PayloadMessage, TransferMechanics
from perpetrator.adapters import apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def _detect_with_policy(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    events = apply_transfer_policy(result.events, langgraph_transfer_policy)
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


def _event(event_id: str, offset: int) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=[PayloadMessage(role="user", content="verdict?")]), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
        transfer=TransferMechanics(control_transfer="linear"),
    )


def test_linear_tagged_visit_is_excluded_from_clustering_like_dispatch():
    # "linear" (an ordinary non-branching transition) is excluded from repeat
    # candidacy on the same principle as "dispatch": only "cycle_back" (or
    # unset/None) is repeat-eligible per spec 4.5's positive allowlist. Two
    # same-agent, same-signature events that would normally cluster (see
    # test_loop.py's test_fires_at_default_threshold_with_low_confidence) must
    # NOT fire when both are tagged "linear".
    a = _event("a", 0)
    b = _event("b", 300)
    graph = build_graph([a, b], [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []
