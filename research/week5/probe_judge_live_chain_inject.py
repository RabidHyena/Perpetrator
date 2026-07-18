"""The live --deep judge gate: does the judge pick the genuine
researcher->checker corruption out of D2's candidate set on MEANING alone,
using the leak-proof LLM checker's own free-text explanation as the failure
description -- never the deterministic oracle's "missing=['F4']" string?

Run once, by hand, with NVIDIA_API_KEY in the environment. Its answer is
recorded as a fixture so every later run is offline and deterministic. The
fixture consumes this measurement; it does not stand in for it.

Never prints or stores the API key.
"""
from __future__ import annotations

import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.deep.nvidia import DEFAULT_MODEL, NvidiaJudgeClient
from perpetrator.deep.prompt import candidate_id
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

TRACE = Path(__file__).parent / "langgraph_chain_inject_live_trace.json"
FIXTURE = Path(__file__).parent / "fixtures" / "chain_inject_verdict.json"


def failure_description(graph) -> str:
    """The checker's own free-text completeness explanation -- never the
    deterministic oracle's answer, and never hand-written. Task 3.5's gate
    already confirmed this text does not name the cut fact."""
    checker_events = [e for e in graph.events_by_id.values() if e.agent == "checker"]
    checker = min(checker_events, key=lambda e: e.t_start)
    json_message = next(m for m in checker.outputs.messages if m.is_json)
    decoded = json.loads(json_message.content)
    return decoded.get("explanation", "")


def main() -> None:
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, chain_inject_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events, text_similarity_threshold=0.15))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates

    by_id = graph.events_by_id
    print(f"D2 produced {len(candidates)} corruption candidates (deterministic, unranked):")
    for c in candidates:
        src, dst = by_id[c.chain[0]], by_id[c.chain[1]]
        print(f"  {candidate_id(c):30s} {src.agent:10s} -> {dst.agent:10s} confidence={c.confidence:.3f}")

    failure_text = failure_description(graph)
    print(f"\nfailure description (checker's own explanation): {failure_text!r}")

    client = NvidiaJudgeClient(model=DEFAULT_MODEL, max_tokens=8192, temperature=0.0)
    cache: dict[str, str] = {}
    verdict = judge_candidates(candidates, failure_text, client, cache=cache, model=DEFAULT_MODEL)

    print("\n=== JUDGE VERDICT ===")
    print(f"decisive: {verdict.decisive}")
    print(f"abstention_reason: {verdict.abstention_reason}")
    for jc in verdict.ranked:
        src = by_id[jc.candidate_id.split("->")[0]]
        print(f"  rank {jc.rank}  relevance {jc.semantic_relevance:.2f}  {src.agent:10s}  {jc.candidate_id}")
        print(f"      {jc.reasoning}")

    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    raw = next(iter(cache.values()))
    FIXTURE.write_text(json.dumps({"model": DEFAULT_MODEL, "raw_response": raw, "failure_description": failure_text}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nrecorded fixture -> {FIXTURE}")


if __name__ == "__main__":
    main()
