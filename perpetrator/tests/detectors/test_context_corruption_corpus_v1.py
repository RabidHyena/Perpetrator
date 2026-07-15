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


def test_positive_injection_trace_produces_the_genuine_corruption_as_a_candidate():
    # week2-fix-4-wordcount-inject.json: the killer-demo trace. D2 is a
    # deterministic CANDIDATE GENERATOR, not a root-cause verdict (see
    # PERPETRATOR_SPEC.md 4.5's redefinition and
    # research/week4/context-corruption-calibration.md for the full
    # investigation -- five separate discriminators, including a rigorous
    # leave-one-out baseline-anomaly sweep across all 32 corpus agent-pair
    # types, were each measured and found NOT to cleanly rank the genuine
    # injected corruption above the ~24-30 other real (non-corrupting)
    # lossy-handoff candidates D2 also legitimately finds on this trace).
    # This test asserts what D2 CAN deterministically guarantee: the
    # genuine injected corruption (sa's truncated output reaching
    # architect) is PRESENT among the candidates -- not that it ranks
    # first, not that it's alone.
    hyps, events = _detect("week2-fix-4-wordcount-inject.json")
    assert hyps, "expected D2 to produce candidates on this trace"

    sa_event_ids = {e.id for e in events if e.agent == "sa"}
    genuine_candidates = [h for h in hyps if h.chain[0] in sa_event_ids]
    assert genuine_candidates, (
        f"expected the genuine sa-chained injected corruption to be present among D2's "
        f"candidates -- got {len(hyps)} total candidates, none chained from the sa event"
    )
