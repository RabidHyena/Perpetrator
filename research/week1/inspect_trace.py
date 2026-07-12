from __future__ import annotations

import sys
from pathlib import Path

# Force UTF-8 on Windows console so Unicode chars in captured LLM output (e.g. box-drawing
# characters in architecture diagrams) don't crash printing — same fix as NoOB's cli.py.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from trace_utils import agent_of, content_attrs, load_spans


def main(path: str) -> None:
    spans = load_spans(Path(path))
    print(f"{len(spans)} spans loaded from {path}")
    for span in spans:
        parent = span.get("parentSpanId")
        print(
            f"\n--- span {span['spanId'][:8]} name={span.get('name')} "
            f"agent={agent_of(span)} parent={parent[:8] if parent else None} ---"
        )
        for key, value in content_attrs(span).items():
            preview = value if len(value) < 300 else value[:300] + "...[truncated]"
            print(f"  {key}: {preview}")


if __name__ == "__main__":
    main(sys.argv[1])
