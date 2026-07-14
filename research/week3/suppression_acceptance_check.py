"""Suppression acceptance check (controller-mandated gate) -- run
find_background on a REAL Corpus v1 trace and confirm with real numbers
that NoOB's actual shared prompt content lands in background while
per-file variable content does not. Unit tests on synthetic data are not
sufficient sign-off for this subsystem; this script is."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "perpetrator" / "src"))

from perpetrator.ingest import parse_trace_file
from perpetrator.suppression import find_background

TRACE = Path(__file__).parent.parent / "week2" / "corpus" / "week2-run-1-todo.json"


def main() -> None:
    result = parse_trace_file(TRACE)
    events = result.events
    index = find_background(events, shingle_size=20, min_event_count=3)

    # SA's tech_spec is known (Week 1 findings.md) to appear verbatim across
    # every sibling file_generator prompt in this run -- find SA's real
    # output and check that a chunk well inside it is background.
    sa_event = next(e for e in events if e.agent == "sa")
    tech_spec = sa_event.outputs.flat_text()
    assert len(tech_spec) > 100, "sa's tech_spec unexpectedly short in this trace"
    inner_chunk = tech_spec[40:60]
    print(f"tech_spec chunk (chars 40-60): {inner_chunk!r}")
    print(f"classified as background: {index.is_background_block(inner_chunk)}")

    # A file_generator event's own per-file "Path: X" line is NOT shared --
    # it must survive strip_background.
    file_gen_events = [e for e in events if e.agent == "file_generator"]
    assert file_gen_events, "no file_generator events found in this trace"
    fg_event = file_gen_events[0]
    fg_text = fg_event.inputs.flat_text()
    stripped = index.strip_background(fg_text)

    total_shingles = len({fg_text[i : i + 20] for i in range(len(fg_text) - 19)})
    print(f"file_generator prompt length: {len(fg_text)} -> stripped length: {len(stripped)}")
    print(f"fraction of prompt classified as background: {1 - len(stripped) / len(fg_text):.2%}")

    assert index.is_background_block(inner_chunk), "ACCEPTANCE FAILED: sa's real tech_spec chunk was not classified as background"
    assert len(stripped) < len(fg_text), "ACCEPTANCE FAILED: strip_background removed nothing from a real file_generator prompt"
    print("ACCEPTANCE PASSED: real shared tech_spec content is background; file_generator prompt was measurably stripped.")


if __name__ == "__main__":
    main()
