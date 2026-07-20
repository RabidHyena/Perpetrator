import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.detectors.candidates import candidate_id
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

ROOT = Path(__file__).resolve().parents[3]
TRACE = ROOT / "research" / "week5" / "langgraph_chain_inject_live_trace.json"
FIXTURE = ROOT / "research" / "week5" / "fixtures" / "chain_inject_verdict.json"


class RecordedClient:
    """Replays the live measurement (research/week5/deep-judge-gate.md) --
    the measurement CONSERVED, not simulated."""

    def __init__(self, raw: str):
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def test_judge_verdict_on_the_addressed_injection_trace_matches_the_recorded_live_measurement():
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, chain_inject_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events, text_similarity_threshold=0.15))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates

    assert candidates, "D2 must produce at least one candidate on this trace"

    verdict = judge_candidates(
        candidates, recorded["failure_description"], RecordedClient(recorded["raw_response"]), model=recorded["model"]
    )

    assert verdict.ranked, "the recorded verdict must parse into a ranking"

    # The live gate (research/week5/deep-judge-gate.md): a single D2 candidate
    # (researcher->checker), and the judge decisively, causally ranked it --
    # not a leaked-answer coincidence, not an ambiguous abstention.
    researcher_to_checker = candidate_id(candidates[0])
    assert verdict.decisive is True
    assert verdict.ranked[0].candidate_id == researcher_to_checker
    assert verdict.ranked[0].semantic_relevance >= 0.9
    assert verdict.abstention_reason is None
