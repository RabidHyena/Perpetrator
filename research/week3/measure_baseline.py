"""Measures Extraction's precision/recall against the manually-annotated
ground-truth sample (research/week3/ground_truth_handoffs.json). Scoped
strictly to the annotated pairs -- this is NOT a claim about every pair in
the corpus, only the ones a human has verified (see extraction-baseline.md
for the honest scope statement)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "perpetrator" / "src"))

from perpetrator.extraction import extract_handoffs
from perpetrator.ingest import parse_trace_file

CORPUS_DIR = Path(__file__).parent.parent / "week2" / "corpus"
GROUND_TRUTH = Path(__file__).parent / "ground_truth_handoffs.json"


def main() -> None:
    ground_truth = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["pairs"]

    tp = fp = fn = 0
    by_trace: dict[str, list[dict]] = {}
    for pair in ground_truth:
        by_trace.setdefault(pair["trace_file"], []).append(pair)

    for trace_file, pairs in by_trace.items():
        result = parse_trace_file(CORPUS_DIR / trace_file)
        handoffs = extract_handoffs(result.events)
        found_pairs = {(h.from_event_id, h.to_event_id) for h in handoffs}
        events_by_agent: dict[str, list[str]] = {}
        for e in result.events:
            events_by_agent.setdefault(e.agent or "", []).append(e.id)

        for gt in pairs:
            from_ids = events_by_agent.get(gt["from_event_agent"], [])
            to_ids = events_by_agent.get(gt["to_event_agent"], [])
            predicted = any((f, t) in found_pairs for f in from_ids for t in to_ids)
            if gt["is_real_handoff"] and predicted:
                tp += 1
            elif gt["is_real_handoff"] and not predicted:
                fn += 1
            elif not gt["is_real_handoff"] and predicted:
                fp += 1
            # true negative (not real, not predicted) doesn't enter precision/recall

    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    print(f"TP={tp} FP={fp} FN={fn}")
    print(f"precision={precision:.3f} recall={recall:.3f}")


if __name__ == "__main__":
    main()
