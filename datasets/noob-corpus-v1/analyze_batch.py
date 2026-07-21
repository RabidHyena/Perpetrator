"""One-off analysis script for the Week 2 Corpus v1 batch.

Reclassifies each run's outcome from its raw capture_run.sh log (not from
run_corpus_batch.sh's own live report, which had two classifier bugs — see
research/week2/corpus/batch-report.md's header for the writeup) and scans
each trace file for which agent nodes actually appeared, to answer the
coverage questions Task 5 requires (qa_node / code_fixer_node reached).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

CORPUS_DIR = Path(__file__).parent
LOG_DIR = CORPUS_DIR / "run-logs"
MANIFEST = CORPUS_DIR / "manifest.json"
EXECUTE_TASK_RE = re.compile(r"^execute_task (\S+)_node$")

RUN_ORDER = [
    "week2-run-1-todo",
    "week2-run-2-bookmarks",
    "week2-run-3-wordcount",
    "week2-run-4-tictactoe",
    "week2-run-5-mdsite",
    "week2-run-6-urlshort",
    "week2-run-7-kanban",
    "week2-run-8-expense",
    "week2-run-9-recipe",
    "week2-run-10-jobqueue",
]


def classify_outcome(log_text: str, pipeline_exit_code: int) -> str:
    if "Timeout: pipeline exceeded" in log_text:
        return "timeout"
    for line in log_text.splitlines():
        if line.startswith("Error:") and re.search(
            r"ResourceExhausted|rate limit|429", line, re.IGNORECASE
        ):
            return "capacity_failure"
    if pipeline_exit_code == 0:
        return "success"
    return "other_error"


def had_transient_429(log_text: str) -> bool:
    return bool(re.search(r"429 Too Many Requests|rate limited, retrying", log_text, re.IGNORECASE))


def had_connection_error(log_text: str) -> bool:
    return "Connection error" in log_text


def nodes_in_trace(trace_path: Path) -> set[str]:
    nodes: set[str] = set()
    with trace_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            payload = json.loads(line)
            for rs in payload.get("resourceSpans", []):
                for ss in rs.get("scopeSpans", []):
                    for span in ss.get("spans", []):
                        m = EXECUTE_TASK_RE.match(span.get("name") or "")
                        if m:
                            nodes.add(m.group(1))
    return nodes


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    by_file = {t["file"]: t for t in manifest["traces"]}

    rows = []
    for run_name in RUN_ORDER:
        trace_file = f"{run_name}.json"
        entry = by_file[trace_file]
        log_text = (LOG_DIR / f"{run_name}.log").read_text(encoding="utf-8", errors="replace")

        outcome = classify_outcome(log_text, entry["pipeline_exit_code"])
        nodes = nodes_in_trace(CORPUS_DIR / trace_file)
        rows.append(
            {
                "run": run_name,
                "idea": entry["idea"],
                "outcome": outcome,
                "duration_s": entry["duration_seconds"],
                "trace_bytes": entry["trace_file_bytes"],
                "nodes": nodes,
                "had_429": had_transient_429(log_text),
                "had_conn_error": had_connection_error(log_text),
            }
        )

    print("| Run | Idea | Outcome | Duration | Last-ish node set | 429 seen | ConnErr |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        node_order = ["ba", "sa", "architect", "file_generator", "test_writer",
                      "reflect", "qa", "code_fixer", "output", "memory"]
        reached = [n for n in node_order if n in r["nodes"]]
        print(
            f"| {r['run']} | {r['idea'][:40]} | {r['outcome']} | {r['duration_s']}s | "
            f"{', '.join(reached)} | {'yes' if r['had_429'] else 'no'} | "
            f"{'yes' if r['had_conn_error'] else 'no'} |"
        )

    print()
    reached_qa = [r["run"] for r in rows if "qa" in r["nodes"]]
    reached_fixer = [r["run"] for r in rows if "code_fixer" in r["nodes"]]
    clean = [r["run"] for r in rows if r["outcome"] == "success" and ("output" in r["nodes"] or "memory" in r["nodes"])]
    any_429 = [r["run"] for r in rows if r["had_429"]]
    any_connerr = [r["run"] for r in rows if r["had_conn_error"]]

    print(f"Reached qa_node ({len(reached_qa)}/10): {reached_qa}")
    print(f"Reached code_fixer_node ({len(reached_fixer)}/10): {reached_fixer}")
    print(f"Clean traces (success + output/memory) ({len(clean)}/10): {clean}")
    print(f"Runs with >=1 transient 429 ({len(any_429)}/10): {any_429}")
    print(f"Runs with Connection error ({len(any_connerr)}/10): {any_connerr}")


if __name__ == "__main__":
    main()
