from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.adapters import apply_outcome_policy, apply_control_transfer_policy, apply_dispatch_index_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.adapters.langgraph import langgraph_control_transfer_policy, langgraph_dispatch_index_policy
from perpetrator.detectors.context_corruption import ContextCorruptionDetector

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def _detect(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    events = apply_control_transfer_policy(events, langgraph_control_transfer_policy)
    events = apply_dispatch_index_policy(events, langgraph_dispatch_index_policy)
    handoffs = extract_handoffs(events)  # REAL default-threshold extraction, not empty
    graph = build_graph(events, handoffs)
    return ContextCorruptionDetector().detect(graph), events


def test_negative_control_does_not_hallucinate_corruption():
    # week2-fix-3-todo-inject.json: injection fired (confirmed at trace level,
    # truncate_sa:0.4) but the stub-QA path never reads the corrupted content --
    # noob_outcome_policy correctly finds no failure-report call anywhere in this
    # trace (verified in Task 3 against all 14 traces), so there is no downstream
    # failure signal for D2 to (wrongly) chain to
    hyps, _ = _detect("week2-fix-3-todo-inject.json")
    assert hyps == [], "known negative control -- injection had no downstream effect, D2 must not invent one"


def test_positive_injection_trace_fires_at_low_confidence_on_the_genuine_corruption():
    # week2-fix-4-wordcount-inject.json: the killer-demo trace. Real injected
    # corruption (truncate_sa:0.25) caused a genuine QA failure. D2 currently
    # produces MANY hypotheses on this trace (measured: 32, most about OTHER,
    # legitimate lossy handoffs this task does not attempt to eliminate --
    # collapsing that down to ~1 reported hypothesis requires Task 11's
    # Jaccard-merge layer, not yet built). This test asserts the SPECIFIC,
    # genuine injected-corruption hit exists and lands at the expected low
    # confidence, not that D2's raw output is already fully precise.
    hyps, events = _detect("week2-fix-4-wordcount-inject.json")
    assert hyps, "expected D2 to fire on this trace"

    sa_event_ids = {e.id for e in events if e.agent == "sa"}
    genuine_hits = [h for h in hyps if h.chain[0] in sa_event_ids and 0.15 <= h.confidence <= 0.3]
    assert genuine_hits, (
        f"expected at least one hypothesis chained from the sa event at confidence in [0.15, 0.3] "
        f"(the genuine truncate_sa:0.25 injection) -- got {len(hyps)} total hypotheses, "
        f"confidences {sorted(h.confidence for h in hyps)}"
    )
