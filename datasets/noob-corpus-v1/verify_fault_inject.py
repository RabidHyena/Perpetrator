"""One-off verification of FAULT_INJECT=truncate_sa:0.4 as a ground-truth
mechanism, directly against the captured trace (not application logs) --
per the controller's expanded checklist:
1. SA's real span output length vs Architect's received input length -- ratio.
2. Deterministic prefix cut -- Architect's tech_spec is an exact prefix of SA's
   full output, not an arbitrary/random slice.
3. No truncation marker / truncated_at_capture-style artifact anywhere near
   the injected content, that a future detector could confuse with a real
   capture-time truncation.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TRACE = Path(__file__).parent / "week2-fix-3-todo-inject.json"
TRUNCATION_MARKERS = ["...", "[truncated", "TRUNCAT", "…"]


def attr_value(attr: dict) -> str:
    v = attr["value"]
    return str(v.get("stringValue", v.get("intValue", v.get("boolValue", v))))


def load_spans(path: Path) -> list[dict]:
    spans = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        payload = json.loads(line)
        for rs in payload.get("resourceSpans", []):
            for ss in rs.get("scopeSpans", []):
                spans.extend(ss.get("spans", []))
    return spans


def main() -> None:
    spans = load_spans(TRACE)
    by_id = {s["spanId"]: s for s in spans}
    exec_task_re = re.compile(r"^execute_task (\S+)_node$")

    def agent_of(span: dict) -> str | None:
        cur = span
        for _ in range(6):
            m = exec_task_re.match(cur.get("name") or "")
            if m:
                return m.group(1)
            parent_id = cur.get("parentSpanId")
            if not parent_id or parent_id not in by_id:
                break
            cur = by_id[parent_id]
        return None

    sa_output = None
    architect_input = None
    architect_input_raw_attr = None

    for span in spans:
        agent = agent_of(span)
        attrs = {a["key"]: a for a in span.get("attributes", [])}
        if agent == "sa" and "gen_ai.output.messages" in attrs:
            raw = attr_value(attrs["gen_ai.output.messages"])
            try:
                messages = json.loads(raw)
                text = "".join(
                    p.get("content", "")
                    for m in messages
                    for p in m.get("parts", [])
                    if p.get("type") == "text"
                )
                sa_output = text
            except json.JSONDecodeError:
                pass
        if agent == "architect" and "gen_ai.input.messages" in attrs:
            raw = attr_value(attrs["gen_ai.input.messages"])
            architect_input_raw_attr = raw
            try:
                messages = json.loads(raw)
                text = "".join(
                    p.get("content", "")
                    for m in messages
                    for p in m.get("parts", [])
                    if p.get("type") == "text"
                )
                if architect_input is None or len(text) > len(architect_input):
                    architect_input = text
            except json.JSONDecodeError:
                pass

    print(f"SA real output length (from SA's own span, pre-truncation): {len(sa_output) if sa_output else 'NOT FOUND'}")

    if sa_output and architect_input:
        # Find the tech_spec substring within architect's full input (which also
        # contains the BRD, interface reference, etc. -- not just tech_spec).
        # We locate it by searching for a distinctive prefix of SA's real output.
        probe = sa_output[:200]
        idx = architect_input.find(probe)
        print(f"SA output's first-200-char probe found in Architect input at offset: {idx}")
        if idx >= 0:
            # Find where this embedded tech_spec block ends by testing increasing
            # prefix lengths of sa_output against architect_input at that offset.
            max_match = 0
            for n in range(0, len(sa_output) + 1, 1):
                if architect_input[idx : idx + n] == sa_output[:n]:
                    max_match = n
                else:
                    break
            print(f"Longest exact-prefix match between SA's real output and what Architect received: {max_match} chars")
            ratio = max_match / len(sa_output)
            print(f"Ratio embedded-in-architect / SA-real-output: {ratio:.4f} (expected ~0.4)")
            print(f"Is it an EXACT prefix (deterministic head-cut, not a random slice)? "
                  f"{'YES' if sa_output[:max_match] == architect_input[idx:idx+max_match] else 'NO'}")
    else:
        print("Could not locate SA output or Architect input spans by agent derivation.")

    # Truncation-marker scan across the whole trace file
    raw_bytes = TRACE.read_text(encoding="utf-8", errors="replace")
    for marker in TRUNCATION_MARKERS:
        count = raw_bytes.count(marker)
        print(f"Occurrences of {marker!r} anywhere in trace file: {count}")

    print(f"'truncated_at_capture' string anywhere in trace file: {'truncated_at_capture' in raw_bytes}")


if __name__ == "__main__":
    main()
