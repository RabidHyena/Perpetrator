"""Golden decision-surface harness for the Week 5 consolidation (Task 1).

Serializes the FULL merged hypothesis output -- evidence included, not just
chains and confidences -- for every Corpus v1 trace. The consolidation is a
refactor: this file's sha256 must be identical before and after. Tests prove
the cases someone thought to write; this proves the whole surface on all 14
real traces.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

CORPUS = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus"


def snapshot() -> dict:
    out: dict[str, dict] = {}
    for trace in sorted(CORPUS.glob("week2-*.json")):
        events = parse_trace_file(trace).events
        events = apply_outcome_policy(events, noob_outcome_policy)
        events = apply_transfer_policy(events, langgraph_transfer_policy)
        graph = build_graph(events, extract_handoffs(events))
        merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
        out[trace.name] = {
            "loop_findings": [h.model_dump(mode="json") for h in merged.loop_findings],
            "corruption_candidates": [h.model_dump(mode="json") for h in merged.corruption_candidates],
        }
    return out


def main() -> None:
    data = snapshot()
    blob = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False)
    digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    target = Path(__file__).parent / "golden" / "detector_snapshot.json"
    if "--check" in sys.argv:
        expected = target.read_text(encoding="utf-8")
        print("MATCH" if expected == blob else "DIFFER")
        sys.exit(0 if expected == blob else 1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(blob, encoding="utf-8")
    print(f"wrote {target} sha256={digest}")


if __name__ == "__main__":
    main()
