"""Golden decision-surface gate over the full corpus.

Serializes the FULL merged hypothesis output -- evidence included, not just
chains and confidences -- for every trace in the corpus, and asserts it is
byte-identical to the recorded snapshot. Targeted tests prove the cases
someone thought to write; this proves the whole surface on all 14 real
traces, and it is what caught three separate regressions during the Week 5
consolidation refactor.

Regenerating (only when a detector change is intended, and only with the
diff reviewed): run this module directly --

    python -m tests.detectors.test_golden_snapshot --update

Line-ending note: the snapshot was originally recorded on Windows via
Path.write_text(), so it carries CRLF. Comparison normalizes newlines rather
than trusting the platform's translation -- the original research-side
harness compared raw read_text() output and would have reported a spurious
DIFFER on any POSIX runner.
"""
from __future__ import annotations

import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

CORPUS = Path(__file__).parent.parent.parent.parent / "datasets" / "noob-corpus-v1"
GOLDEN = Path(__file__).parent.parent / "fixtures" / "detector_snapshot.json"


def _snapshot() -> str:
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
    return json.dumps(out, sort_keys=True, indent=2, ensure_ascii=False)


def test_detector_decision_surface_matches_the_golden_snapshot():
    expected = GOLDEN.read_text(encoding="utf-8").replace("\r\n", "\n")
    actual = _snapshot().replace("\r\n", "\n")
    assert actual == expected, (
        "the detector decision surface changed on at least one corpus trace -- "
        "if the change is intended, regenerate the snapshot and review the diff"
    )


if __name__ == "__main__":  # pragma: no cover - maintenance entry point
    import sys

    if "--update" in sys.argv:
        GOLDEN.write_text(_snapshot(), encoding="utf-8", newline="\n")
        print(f"wrote {GOLDEN}")
    else:
        print("pass --update to regenerate the snapshot")
