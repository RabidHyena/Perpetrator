"""Gate 1: run the real killer-demo (chain_inject) pipeline through both
Reporter renderers, with and without --deep, and print the verbatim
output for human review -- the visual closure of the killer-demo this
whole project has been building toward. Pipeline sequence copied verbatim
from perpetrator/tests/deep/test_chain_inject_verdict.py, same convention
as research/week6/redaction_gate.py (self-contained, not imported from a
test module)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.report.json_report import render_json
from perpetrator.report.terminal import render_terminal

REPO_ROOT = Path(__file__).parent.parent.parent
TRACE = REPO_ROOT / "research/week5/langgraph_chain_inject_live_trace.json"
FIXTURE = REPO_ROOT / "research/week5/fixtures/chain_inject_verdict.json"


class _RecordedClient:
    def __init__(self, raw: str) -> None:
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def main() -> None:
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, chain_inject_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events, text_similarity_threshold=0.15))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))

    print("=== WITHOUT --deep ===")
    print(render_terminal(merged))

    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    verdict = judge_candidates(
        merged.corruption_candidates, recorded["failure_description"],
        _RecordedClient(recorded["raw_response"]), model=recorded["model"],
    )

    print("\n=== WITH --deep ===")
    print(render_terminal(merged, judge_verdict=verdict))

    print("\n=== --json (with --deep) ===")
    report = render_json(merged, judge_verdict=verdict)
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
