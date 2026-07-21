"""One-off script: add ground-truth `label` field to each Corpus v1 manifest
entry, per the controller's three-class decision (spec 3.4 failure_type
taxonomy for the two failure classes; clean baselines are not a failure_type
member, so failure_type=None there).
"""
from __future__ import annotations

import json
from pathlib import Path

MANIFEST = Path(__file__).parent / "manifest.json"

LABELS: dict[str, dict] = {
    "week2-run-1-todo.json": {
        "failure_type": None,
        "class": "clean_baseline",
        "mechanism": "organic",
        "notes": "Clean end-to-end pass; QA approved without code_fixer_node invocation.",
    },
    "week2-run-9-recipe.json": {
        "failure_type": None,
        "class": "clean_baseline",
        "mechanism": "organic",
        "notes": "Clean end-to-end pass; QA approved without code_fixer_node invocation.",
    },
    "week2-run-4-tictactoe.json": {
        "failure_type": "hard_error",
        "class": "hard_error",
        "mechanism": "organic",
        "notes": (
            "Network Connection error exhausted all 3 network-retry attempts "
            "during sa_node/architect_node; pipeline terminated before reaching qa_node."
        ),
    },
}
_LOOP_NOTES = (
    "qa->code_fixer->reflect loop entered at least once; run truncated by the "
    "3600s pipeline_timeout_seconds ceiling while still inside that loop, not resolved."
)
for f in (
    "week2-run-2-bookmarks.json",
    "week2-run-3-wordcount.json",
    "week2-run-5-mdsite.json",
    "week2-run-6-urlshort.json",
    "week2-run-7-kanban.json",
    "week2-run-8-expense.json",
    "week2-run-10-jobqueue.json",
):
    LABELS[f] = {
        "failure_type": "loop",
        "class": "code_fixer_loop_truncated",
        "mechanism": "organic",
        "notes": _LOOP_NOTES,
    }


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for entry in manifest["traces"]:
        entry["label"] = LABELS[entry["file"]]
    MANIFEST.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Labeled {len(manifest['traces'])} entries in {MANIFEST}")


if __name__ == "__main__":
    main()
