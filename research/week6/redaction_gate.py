"""Produces verbatim before/after redaction output for both acceptance
scenarios (Task 5), for human review -- 'show what was redacted with your
own eyes on both traces', same discipline as every prior gate in this
project (deep-judge-gate.md, checker-differential-live.md, etc.).

Scenario 2's pipeline sequence is intentionally duplicated from
perpetrator/tests/redact/test_acceptance_no_false_positives.py rather than
imported from the test module, matching this project's existing convention
of self-contained research/ scripts (e.g. probe_judge_live_chain_inject.py)."""
from __future__ import annotations

import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.models import Evidence, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses, redact_verdict

REPO_ROOT = Path(__file__).parent.parent.parent
TRACE = REPO_ROOT / "research/week5/langgraph_chain_inject_live_trace.json"
FIXTURE = REPO_ROOT / "research/week5/fixtures/chain_inject_verdict.json"

_LEAK_SHAPED_DUMP = (
    "{'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', "
    "'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz', "
    "'base_url': 'https://integrate.api.nvidia.com/v1'}"
)


class _RecordedClient:
    def __init__(self, raw: str) -> None:
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def scenario_secret_leak() -> None:
    print("=== SCENARIO 1: synthetic crewai-leak-shaped secret ===")
    hypothesis = RootCauseHypothesis(
        chain=["researcher", "checker"],
        failure_type="context_corruption",
        confidence=0.8,
        narrative=f"Lost content: {_LEAK_SHAPED_DUMP}",
        evidence=[Evidence(event_id="researcher", quote=_LEAK_SHAPED_DUMP, field="lost_content")],
        detector="D2",
    )
    print("BEFORE narrative:", hypothesis.narrative)
    print("BEFORE quote:    ", hypothesis.evidence[0].quote)
    [redacted] = redact_hypotheses([hypothesis])
    print("AFTER  narrative:", redacted.narrative)
    print("AFTER  quote:    ", redacted.evidence[0].quote)


def scenario_killer_demo() -> None:
    print("\n=== SCENARIO 2: real killer-demo (chain_inject) content ===")
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, chain_inject_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events, text_similarity_threshold=0.15))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates

    redacted_candidates = redact_hypotheses(candidates)
    for original, red in zip(candidates, redacted_candidates):
        print("BEFORE narrative:", original.narrative)
        print("AFTER  narrative:", red.narrative)
        for orig_ev, red_ev in zip(original.evidence, red.evidence):
            print(f"BEFORE quote [{orig_ev.field}]:", orig_ev.quote)
            print(f"AFTER  quote [{red_ev.field}]:", red_ev.quote)

    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    verdict = judge_candidates(
        candidates, recorded["failure_description"], _RecordedClient(recorded["raw_response"]), model=recorded["model"]
    )
    redacted_verdict = redact_verdict(verdict)
    for original, red in zip(verdict.ranked, redacted_verdict.ranked):
        print("BEFORE reasoning:", original.reasoning)
        print("AFTER  reasoning:", red.reasoning)


if __name__ == "__main__":
    scenario_secret_leak()
    scenario_killer_demo()
