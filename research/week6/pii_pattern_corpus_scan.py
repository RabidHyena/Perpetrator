"""Runs each PII pattern individually over every Corpus v1 trace and the
killer-demo (chain_inject) trace, printing every match with context, so a
human can eyeball false positives before the patterns are trusted anywhere
near real report output. Same measure-before-trust discipline as every
detector gate in this project (see .superpowers/sdd/progress.md)."""
from __future__ import annotations

from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.redact.patterns import PII_PATTERNS

REPO_ROOT = Path(__file__).parent.parent.parent
CORPUS_FILES = sorted((REPO_ROOT / "research/week2/corpus").glob("week2-*.json"))
KILLER_DEMO = REPO_ROOT / "research/week5/langgraph_chain_inject_live_trace.json"


def scan_file(path: Path) -> None:
    result = parse_trace_file(path)
    print(f"\n=== {path.name} ({len(result.events)} events) ===")
    for event in result.events:
        for label, payload in (("inputs", event.inputs), ("outputs", event.outputs)):
            text = payload.flat_text()
            for name, pattern in PII_PATTERNS:
                for m in pattern.finditer(text):
                    start = max(0, m.start() - 30)
                    end = min(len(text), m.end() + 30)
                    context = text[start:end].replace("\n", " ")
                    print(f"  [{name}] event={event.id} {label}: ...{context}...")


def main() -> None:
    for f in CORPUS_FILES:
        scan_file(f)
    scan_file(KILLER_DEMO)


if __name__ == "__main__":
    main()
