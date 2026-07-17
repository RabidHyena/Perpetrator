# Task 3 (`--deep` Judge) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> **Predecessor documents:** `docs/superpowers/specs/2026-07-17-task3-deep-judge-design.md` (the approved design this plan implements) and `docs/superpowers/plans/2026-07-16-week5-consolidation-d3-deep.md` (Tasks 1-2 of Week 5, already complete — this plan is Week 5's Task 3, renumbered 3.1-3.7 to match the design doc).

**Goal:** Make the addressed-injection substrate (`research/week5/langgraph_chain_inject.py`) actually readable by the engine, get D2 to produce a real corruption candidate from it, replace the leaking deterministic checker with a genuine LLM checker, and run a live semantic judge that attributes the failure to the correct lost content — with reasoning read by a human, not just a boolean flag.

**Architecture:** A new `perpetrator.ingest.schema_langgraph_task` version-matrix row reads LangGraph `execute_task <node>` spans (`gen_ai.task.input`/`.output`) that `schema_v1` cannot see. `LossReport` gains `lost_spans` (contiguous unmatched text runs, not just a fraction). D2's candidacy predicate gains a third OR-clause (`bool(lost_spans)`) — the one detector-behavior change this task makes, gated on a corpus-wide noise measurement. A new `perpetrator.adapters.chain_inject` outcome policy and a redesigned, leak-proof LLM `checker_node` give D2 something genuine to reach. A new `perpetrator.deep` package (`JudgeClient` Protocol, offline prompt builder, ranking-first verdict model, payload-hash cache) is the semantic layer itself, live-gated against NVIDIA NIM.

**Tech Stack:** Python ≥3.11, pydantic v2, networkx, xxhash (existing deps). New optional extra `deep` → `openai>=1.0` (HTTP client against NVIDIA NIM's OpenAI-compatible endpoint, imported lazily, never on the default path). The live `checker_node` (in `research/week5/`, run under the NoOB venv per the substrate's existing convention) uses `langchain_openai.ChatOpenAI`, already a NoOB dependency, so `LangchainInstrumentor` captures it automatically.

## Global Constraints

- **Publishability is OUT OF SCOPE.** Reporter, `--redact`, README, packaging, corpus expansion, historical storage: do not touch.
- **`.env` is read-only and invisible.** Never read, print, edit, or cat it. Secrets via `os.environ` only; never echo a key value into any output, log, or committed file.
- **`perp analyze` without `--deep` = zero network calls** (§4.8, a claimed and testable property).
- **Token economy (§3.3):** deterministic checks always precede judges; only candidates on the path to the failure are judged; verdicts cached by hash of the payload material.
- **Never "cause", always "hypothesis + confidence + evidence"** (§3.4, §10).
- **Baseline to preserve going in:** `110 passed, 1 skipped` (`.venv/Scripts/python.exe -m pytest -q` from `perpetrator/`, current state after Week 5 Tasks 1-2).
- **`goto` spans are NOT parsed this task** — measured unnecessary (`prune_candidates`'s existing depth-window pairing finds the loss from plain `execute_task` events alone). Track as follow-up debt only if a future need appears.
- **Substrate is `research/week5/langgraph_chain_inject.py` / `langgraph_chain_inject_trace.json`, never `wordcount-inject`** (that trace's failure is Docker-404, not corruption).
- **Two hard gates, in order:** Task 3.3's corpus-wide candidacy-extension measurement must read clean (or be resolved with the controller) before 3.4 is built on the extended predicate. Task 3.5's live checker differential must show leak-free `checker_raw` output (grep-verified, no "F4"/"beryllium") before 3.7 runs the judge.
- All measurement scripts and findings go under `research/week5/`. Plans/specs/docs are the only docs touched otherwise.
- Live LLM calls (3.5's checker, 3.7's judge) require `NVIDIA_API_KEY` in the environment and run under the NoOB venv (`research/week5/langgraph_chain_inject.py`'s existing convention: `langgraph` + `opentelemetry-instrumentation-langchain` live there, not in `perpetrator/.venv`). If the key is not set, ask the controller to run the script themselves via `! <command>` — never read `.env` to work around it.

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `src/perpetrator/ingest/schema_langgraph_task.py` | New version-matrix row: `execute_task <node>` spans → `Event` | 3.1 |
| `src/perpetrator/ingest/dispatch.py` | Register the new row | 3.1 |
| `src/perpetrator/models.py` | + `LossReport.lost_spans`; + `JudgedCandidate`, `JudgeVerdict` | 3.2, 3.6 |
| `src/perpetrator/extraction/text.py` | Record contiguous lost spans | 3.2 |
| `src/perpetrator/detectors/context_corruption.py` | Candidacy predicate gains `bool(lost_spans)`; evidence cites lost content | 3.3, 3.4 |
| `src/perpetrator/adapters/chain_inject.py` | `chain_inject_outcome_policy` for this substrate | 3.5 |
| `research/week5/langgraph_chain_inject_live.py` | LLM `checker_node` variant of the injection stand (never overwrites the deterministic mechanism-proof original) | 3.5 |
| `src/perpetrator/deep/{__init__,prompt,judge}.py` | `JudgeClient` Protocol, prompt builder, ranking verdict, cache | 3.6 |
| `src/perpetrator/deep/nvidia.py` | Live NIM client (only import site of `openai`) | 3.7 |
| `research/week5/probe_judge_live_chain_inject.py` | Live judge gate on the addressed-injection substrate | 3.7 |

---

# TASK 3.1 — Ingest row for LangGraph task spans

**Files:**
- Create: `perpetrator/src/perpetrator/ingest/schema_langgraph_task.py`, `perpetrator/tests/ingest/test_schema_langgraph_task.py`
- Modify: `perpetrator/src/perpetrator/ingest/dispatch.py`

**Interfaces:**
- Produces: `schema_langgraph_task.detect(span: dict) -> bool`, `schema_langgraph_task.build_event(span: dict, by_id: dict, trace_id: str) -> Event | None`, `schema_langgraph_task.derive_agent(span: dict) -> str | None`

**Why a new row, not a change to `schema_v1`:** `dispatch.py`'s own comment defines the extension point ("Add a new row by appending here; existing rows are never modified for a new schema version"). `schema_v1.detect()` keys on `gen_ai.{input,output}.messages` — LLM-call spans. This substrate's `researcher_node`/`writer_node` are plain Python (no LLM at all); their only trace representation is the `execute_task <node>` task span, carrying `gen_ai.task.input`/`gen_ai.task.output` — a different attribute vocabulary schema_v1 was never meant to read.

**Why name-gated, not just attribute-gated:** the aggregate `LangGraph.workflow` span (the whole-graph invocation) *also* carries `gen_ai.task.input`/`gen_ai.task.output` — verified directly in the raw trace. Gating on both the span name (`^execute_task (\S+)$`) and the attribute keys excludes it; attribute-only gating (schema_v1's style) would misread the whole-graph span as a single node's execution.

- [ ] **Step 1: Write the failing tests**

Create `perpetrator/tests/ingest/test_schema_langgraph_task.py`:

```python
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.ingest.schema_langgraph_task import build_event, derive_agent, detect

CHAIN_INJECT_TRACE = Path(__file__).parent.parent.parent.parent / "research" / "week5" / "langgraph_chain_inject_trace.json"
COMMAND_PROBE_TRACE = Path(__file__).parent.parent.parent.parent / "research" / "week5" / "langgraph_command_trace.json"


def _span(name, attrs, span_id="s1", parent_id=None, start="1000000000", end="2000000000"):
    return {
        "spanId": span_id,
        "parentSpanId": parent_id,
        "traceId": "t1",
        "name": name,
        "startTimeUnixNano": start,
        "endTimeUnixNano": end,
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attrs.items()],
    }


def test_detect_matches_execute_task_span_with_task_output():
    span = _span("execute_task researcher_node", {"gen_ai.task.output": '{"outputs": {}}'})
    assert detect(span) is True


def test_detect_rejects_the_aggregate_workflow_span():
    # LangGraph.workflow ALSO carries gen_ai.task.input/output (the whole-graph
    # input/output) -- name-gating must exclude it, not just attribute-gating.
    span = _span("LangGraph.workflow", {"gen_ai.task.input": '{"inputs": {}}', "gen_ai.task.output": '{"outputs": {}}'})
    assert detect(span) is False


def test_detect_rejects_goto_spans():
    span = _span("goto checker_node", {"langgraph.command.source_node": "writer_node", "langgraph.command.goto_node": "checker_node"})
    assert detect(span) is False


def test_detect_rejects_llm_call_spans_with_different_attribute_vocabulary():
    span = _span("ChatOpenAI.chat", {"gen_ai.input.messages": "[]", "gen_ai.output.messages": "[]"})
    assert detect(span) is False


def test_derive_agent_strips_trailing_node_suffix():
    assert derive_agent(_span("execute_task writer_node", {})) == "writer"


def test_derive_agent_keeps_name_without_node_suffix():
    assert derive_agent(_span("execute_task node_a", {})) == "node_a"


def test_derive_agent_none_for_non_execute_task_span():
    assert derive_agent(_span("goto writer_node", {})) is None


def test_build_event_unwraps_command_update_payload():
    # writer_node returns Command(goto=..., update={"draft": ...}) -- the
    # addressed payload is under outputs.update, not outputs directly.
    span = _span(
        "execute_task writer_node",
        {
            "gen_ai.task.input": '{"inputs": {"draft": "fifteen facts here"}}',
            "gen_ai.task.output": '{"outputs": {"graph": null, "update": {"draft": "fourteen facts here"}, "resume": null, "goto": "checker_node"}}',
            "gen_ai.task.status": "success",
        },
    )
    event = build_event(span, {"s1": span}, "t1")
    assert event is not None
    assert event.agent == "writer"
    assert event.status == "ok"
    assert '"draft": "fifteen facts here"' in event.inputs.messages[0].content
    assert '"draft": "fourteen facts here"' in event.outputs.messages[0].content
    assert '"update"' not in event.outputs.messages[0].content  # unwrapped, not the raw Command envelope


def test_build_event_uses_plain_dict_output_when_no_command_envelope():
    # checker_node returns a plain dict (no Command) -- outputs IS the state
    # directly, nothing to unwrap.
    span = _span(
        "execute_task checker_node",
        {
            "gen_ai.task.input": '{"inputs": {"draft": "fourteen facts here"}}',
            "gen_ai.task.output": '{"outputs": {"verdict": "FAIL"}}',
            "gen_ai.task.status": "success",
        },
    )
    event = build_event(span, {"s1": span}, "t1")
    assert event is not None
    assert '"verdict": "FAIL"' in event.outputs.messages[0].content


def test_build_event_returns_none_without_task_input_or_output():
    span = _span("execute_task researcher_node", {"some.other.attr": "x"})
    assert build_event(span, {"s1": span}, "t1") is None


def test_build_event_status_error_when_task_status_not_success():
    span = _span("execute_task checker_node", {"gen_ai.task.output": '{"outputs": {}}', "gen_ai.task.status": "error"})
    event = build_event(span, {"s1": span}, "t1")
    assert event.status == "error"


def test_parse_trace_file_reads_the_real_chain_inject_trace():
    result = parse_trace_file(CHAIN_INJECT_TRACE)
    assert result.skipped == 0
    agents = {e.agent for e in result.events}
    assert agents == {"researcher", "writer", "checker"}
    by_agent = {e.agent: e for e in result.events}
    assert "beryllium" in by_agent["researcher"].outputs.flat_text()
    assert "beryllium" not in by_agent["writer"].outputs.flat_text()
    assert "beryllium" not in by_agent["checker"].inputs.flat_text()


def test_parse_trace_file_reads_the_real_command_probe_trace():
    result = parse_trace_file(COMMAND_PROBE_TRACE)
    agents = {e.agent for e in result.events}
    assert agents == {"node_a", "node_b", "node_c"}
```

- [ ] **Step 2: Run to verify failure**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/ingest/test_schema_langgraph_task.py -q
```
Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.ingest.schema_langgraph_task'`.

- [ ] **Step 3: Implement the schema row**

Create `perpetrator/src/perpetrator/ingest/schema_langgraph_task.py`:

```python
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage

SCHEMA_ID = "langgraph-task-spans-v1"

_TASK_INPUT_KEY = "gen_ai.task.input"
_TASK_OUTPUT_KEY = "gen_ai.task.output"
_TASK_STATUS_KEY = "gen_ai.task.status"
_EXECUTE_TASK_RE = re.compile(r"^execute_task (\S+)$")


def detect(span: dict) -> bool:
    """True for a LangGraph node's task-level span: named 'execute_task
    <node>' (any node-naming convention -- unlike schema_v1's LLM-call rows,
    no '_node' suffix is assumed) and carrying gen_ai.task.input or
    gen_ai.task.output.

    Name-gated, not just attribute-gated like schema_v1.detect: the
    aggregate 'LangGraph.workflow' span (the whole-graph invocation) ALSO
    carries gen_ai.task.input/output -- the whole-graph input/output, not
    one node's. Attribute-only gating would misread it as a node execution.
    'goto' spans (langgraph.command.source_node/goto_node) are excluded by
    the same name gate -- this row deliberately does not read them (see
    plan's Global Constraints: measured unnecessary for this substrate)."""
    name = span.get("name") or ""
    if not _EXECUTE_TASK_RE.match(name):
        return False
    keys = {a["key"] for a in span.get("attributes", [])}
    return _TASK_INPUT_KEY in keys or _TASK_OUTPUT_KEY in keys


def _attr_value(attr: dict) -> str:
    v = attr["value"]
    return str(v.get("stringValue", v.get("intValue", v.get("boolValue", v))))


def _attrs_by_key(span: dict) -> dict[str, str]:
    return {a["key"]: _attr_value(a) for a in span.get("attributes", [])}


def _task_payload(raw_json: str, direction: str) -> dict:
    """Extract a node's own state content from gen_ai.task.{input,output}.

    Input shape: {"inputs": {...state...}, "tags": [...], ...}.
    Output shape for a Command(goto=,update=)-returning node:
    {"outputs": {"graph": null, "update": {...state...}, "resume": null,
    "goto": "..."}, ...} -- the ADDRESSED payload is under .update, which is
    what this function returns. A node returning a plain dict (no Command,
    e.g. a terminal node) has output shape {"outputs": {...state...}, ...}
    directly -- no "update" key to unwrap, so the extracted dict is used
    as-is. Both shapes are handled by the same rule: unwrap "update" if
    present, else use the extracted dict as-is."""
    if not raw_json:
        return {}
    try:
        decoded = json.loads(raw_json)
    except json.JSONDecodeError:
        return {}
    outer = decoded.get(direction, {})
    if not isinstance(outer, dict):
        return {}
    if "update" in outer and isinstance(outer["update"], dict):
        return outer["update"]
    return outer


def derive_agent(span: dict) -> str | None:
    """Node name from the span's own name -- 'execute_task <node>' -- with a
    trailing '_node' suffix stripped for readability where present
    (langgraph_chain_inject.py's nodes end in '_node'; the command-probe
    stand's node_a/node_b/node_c do not -- both conventions are handled)."""
    m = _EXECUTE_TASK_RE.match(span.get("name") or "")
    if m is None:
        return None
    raw = m.group(1)
    return raw[:-5] if raw.endswith("_node") else raw


def _to_datetime(nanos: str) -> datetime:
    return datetime.fromtimestamp(int(nanos) / 1e9, tz=timezone.utc)


def build_event(span: dict, by_id: dict[str, dict], trace_id: str) -> Event | None:
    attrs = _attrs_by_key(span)
    if _TASK_INPUT_KEY not in attrs and _TASK_OUTPUT_KEY not in attrs:
        return None

    input_content = _task_payload(attrs.get(_TASK_INPUT_KEY, ""), "inputs")
    output_content = _task_payload(attrs.get(_TASK_OUTPUT_KEY, ""), "outputs")

    input_messages = (
        [PayloadMessage(role="state", content=json.dumps(input_content, sort_keys=True), is_json=True)]
        if input_content else []
    )
    output_messages = (
        [PayloadMessage(role="state", content=json.dumps(output_content, sort_keys=True), is_json=True)]
        if output_content else []
    )

    return Event(
        id=span["spanId"],
        trace_id=trace_id,
        parent_id=span.get("parentSpanId") or None,
        agent=derive_agent(span),
        kind=EventKind.DECISION,
        t_start=_to_datetime(span["startTimeUnixNano"]),
        t_end=_to_datetime(span["endTimeUnixNano"]),
        inputs=Payload(messages=input_messages),
        outputs=Payload(messages=output_messages),
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        status="ok" if attrs.get(_TASK_STATUS_KEY) == "success" else "error",
        attrs=attrs,
    )
```

- [ ] **Step 4: Register the new row in dispatch.py**

In `perpetrator/src/perpetrator/ingest/dispatch.py`, update the import and `_SCHEMA_ROWS`:

```python
from perpetrator.ingest import schema_v1, schema_langgraph_task

# Version matrix (spec 4.1) — ordered list of (detect, build_event) pairs.
# Add a new row by appending here; existing rows are never modified for a
# new schema version. schema_v1 is LLM-call spans (Week 1); schema_langgraph_task
# is LangGraph node task spans without LLM messages (Week 5, spec 3.6's
# addressed-transfer substrate).
_SCHEMA_ROWS = [
    (schema_v1.detect, schema_v1.build_event),
    (schema_langgraph_task.detect, schema_langgraph_task.build_event),
]
```

- [ ] **Step 5: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/ingest/test_schema_langgraph_task.py -q
```
Expected: 13 passed.

- [ ] **Step 6: Run the full suite**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `123 passed, 1 skipped` (110 + 13 new; Corpus v1's own traces are untouched since the new row's `detect()` never matches schema_v1's LLM-call span shape).

- [ ] **Step 7: Commit**

```bash
git add perpetrator/src/perpetrator/ingest/schema_langgraph_task.py perpetrator/src/perpetrator/ingest/dispatch.py perpetrator/tests/ingest/test_schema_langgraph_task.py
git commit -m "feat(ingest): new version-matrix row for LangGraph task spans without LLM messages

schema_v1 keys on gen_ai.{input,output}.messages; the addressed-injection
substrate's plain-Python nodes only emit gen_ai.task.{input,output} on their
execute_task span. Reads both real Week 5 measurement-stand traces end to
end (13 new tests); goto spans deliberately not parsed (measured
unnecessary). Corpus v1 unaffected -- new row, no existing row touched."
```

---

# TASK 3.2 — Extraction records WHAT was lost, not only how much

**Files:**
- Modify: `perpetrator/src/perpetrator/models.py` (`LossReport.lost_spans`), `perpetrator/src/perpetrator/extraction/text.py`
- Test: `perpetrator/tests/extraction/test_text.py`

**Interfaces:**
- Produces: `LossReport.lost_spans: list[str]`

**Why this exists:** the killer-demo trace's own handoff reports know *how much* vanished (`fraction_transferred`) but not *what* — `_ngram_blocks` tiles text into fixed 20-char chunks and throws the unmatched ones away. This step reconstructs readable, contiguous spans from those unmatched tiles so a semantic consumer (the judge) has real material.

**Purely additive:** D2's candidacy predicate (Task 3.3) is not touched in this task. Task 1's golden snapshot (`research/week5/golden/detector_snapshot.json`) must still `MATCH` after this step alone.

- [ ] **Step 1: Write the failing test**

Read `perpetrator/tests/extraction/test_text.py` first to match its existing `_event`/background helper conventions exactly, then add:

```python
def test_match_text_records_contiguous_lost_spans_not_just_a_fraction():
    # A's output has three distinct 20-char-tiled regions; B's input carries
    # only the middle one. The two lost regions must come back as CONTIGUOUS
    # readable spans -- not as a bag of 20-char tiles, which no semantic
    # consumer (the --deep judge, spec 3.3) could reason about.
    head = "AUTH SPEC: tokens must expire after 900 seconds exactly here. "
    middle = "CORE: the parser reads stdin and writes stdout in one pass ok. "
    tail = "API CONTRACT: every error response is a JSON object with code. "
    a = _event("a", outputs=head + middle + tail)
    b = _event("b", inputs="PROMPT WRAPPER >>> " + middle + " <<< END")

    handoff = match_text(a, b, _no_background(), min_block_size=20, similarity_threshold=0.15)

    assert handoff is not None
    assert 0.0 < handoff.loss_report.fraction_transferred < 1.0
    assert any("AUTH SPEC" in span for span in handoff.loss_report.lost_spans)
    assert any("API CONTRACT" in span for span in handoff.loss_report.lost_spans)
    # contiguity: the auth span is one readable run, not many 20-char shards
    auth_span = next(s for s in handoff.loss_report.lost_spans if "AUTH SPEC" in s)
    assert len(auth_span) > 20


def test_match_text_reports_no_lost_spans_when_everything_transferred():
    a = _event("a", outputs="the complete payload travels verbatim to the recipient here")
    b = _event("b", inputs="WRAPPER the complete payload travels verbatim to the recipient here END")

    handoff = match_text(a, b, _no_background(), min_block_size=20, similarity_threshold=0.5)

    assert handoff is not None
    assert handoff.loss_report.fraction_transferred == 1.0
    assert handoff.loss_report.lost_spans == []
```

(If the file's own helper is named differently from `_event`/`_no_background`, use the file's actual names — match its conventions, don't introduce new ones.)

- [ ] **Step 2: Run it to verify it fails**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/extraction/test_text.py -q
```
Expected: FAIL — `LossReport` has no attribute `lost_spans`.

- [ ] **Step 3: Add the field to `LossReport`**

In `perpetrator/src/perpetrator/models.py`, inside `LossReport`, after `lost_sections`:

```python
    lost_spans: list[str] = []
```

Extend the class docstring:

```
    lost_spans holds the contiguous runs of source content that did NOT reach
    the recipient (text mode) -- spec 4.2 point 4's "потерянные блоки", the
    half of the loss report that went unimplemented until Week 5. Recording
    only fraction_transferred answers "how much vanished" but not "what",
    and "what" is precisely the material a semantic consumer needs: the
    --deep judge (spec 3.3) compares the SEMANTICS of what was lost against
    what the downstream failure was about. Spans, not the raw fixed-size
    block tiles, because adjacent unmatched tiles are contiguous in the
    source and a bag of 20-char shards is not something meaning can be read
    from. Structured mode populates lost_fields instead; lost_sections
    (real markdown/structural sections) remains unimplemented.
```

- [ ] **Step 4: Reconstruct spans in `match_text`**

In `perpetrator/src/perpetrator/extraction/text.py`, add above `match_text`:

```python
def _contiguous_lost_spans(blocks: list[str], matched_flags: list[bool], max_spans: int = 20, max_span_len: int = 4000) -> list[str]:
    """Merge runs of adjacent unmatched blocks back into contiguous source
    text. Blocks are consecutive tiles of the same string, so a run of
    unmatched ones is a real, readable region of A's output that never
    reached B -- unlike the tiles themselves."""
    spans: list[str] = []
    current: list[str] = []
    for block, matched in zip(blocks, matched_flags):
        if matched:
            if current:
                spans.append("".join(current)[:max_span_len])
                current = []
        else:
            current.append(block)
    if current:
        spans.append("".join(current)[:max_span_len])
    return spans[:max_spans]
```

Read the existing block-matching section of `match_text` (the block containing `matched_blocks = [...]`, `fraction = ...`, and the `return Handoff(...)`) and replace it so that `matched_flags` (a parallel boolean list over `a_blocks`) is computed once and used both for `matched_blocks` and for the new `lost_spans`:

```python
    matched_flags = [blk in b_variable for blk in a_blocks]
    matched_blocks = [blk for blk, matched in zip(a_blocks, matched_flags) if matched]
    fraction = len(matched_blocks) / len(a_blocks)
    if fraction < similarity_threshold:
        return None

    confidence = min(0.85, 0.3 + 0.55 * fraction)

    return Handoff(
        from_event_id=a.id,
        to_event_id=b.id,
        carried_content=" ".join(matched_blocks)[:2000],
        mode="text",
        confidence=confidence,
        loss_report=LossReport(
            fraction_transferred=fraction,
            lost_spans=_contiguous_lost_spans(a_blocks, matched_flags),
            truncated_at_capture_involved=truncated_involved,
        ),
    )
```

Leave the exact-substring fast path (the branch that returns before block-tiling begins, already `fraction_transferred=1.0`) untouched — it has no spans to lose by construction.

- [ ] **Step 5: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `125 passed, 1 skipped` (123 + 2 new).

- [ ] **Step 6: Verify detector behavior is unchanged**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Expected: `MATCH`. This is a pure addition; a `DIFFER` means something downstream started reading `lost_spans` that shouldn't yet.

- [ ] **Step 7: Confirm the addressed-injection trace now has judgeable material**

```bash
cd perpetrator && .venv/Scripts/python.exe - << 'PY'
import sys; sys.path.insert(0, "src")
from pathlib import Path
from perpetrator.extraction import extract_handoffs
from perpetrator.ingest import parse_trace_file

events = parse_trace_file(Path("../research/week5/langgraph_chain_inject_trace.json")).events
by = {e.id: e for e in events}
for h in extract_handoffs(events, text_similarity_threshold=0.15):
    src, dst = by[h.from_event_id].agent, by[h.to_event_id].agent
    print(f"{src:12s} -> {dst:12s} fraction={h.loss_report.fraction_transferred:.3f} spans={len(h.loss_report.lost_spans)}")
    for s in h.loss_report.lost_spans[:2]:
        print("  LOST:", repr(s[:150]))
PY
```
Expected: a `researcher -> checker` (or similar cross-hop pair, since `prune_candidates` pairs every event with up to 10 preceding same-trace events) line with `fraction` well below 1.0 and at least one lost span containing "beryllium". The `writer -> checker` line (the literal addressed edge) is expected at `fraction=1.000`, `spans=0` — correctly: nothing was lost in that specific wire transfer, the fact was already dropped inside `writer_node`. **If no pair shows the beryllium span, stop: the ingest row or the block-matching parameters need investigation before Task 3.3 can be measured meaningfully.**

- [ ] **Step 8: Commit**

```bash
git add perpetrator/src/perpetrator/models.py perpetrator/src/perpetrator/extraction/text.py perpetrator/tests/extraction/test_text.py
git commit -m "feat(extraction): record contiguous lost spans in LossReport -- closes spec 4.2 p4's unimplemented half

fraction_transferred said how much vanished, never what. Purely additive:
D2's candidacy predicate doesn't read lost_spans yet, golden snapshot MATCHes."
```

---

# TASK 3.3 — D2 candidacy extension (the one detector-behavior change) — GATE

**Files:**
- Modify: `perpetrator/src/perpetrator/detectors/context_corruption.py`
- Create: `research/week5/measure_candidacy_extension.py`, `research/week5/task3-candidacy-extension-gate.md`
- Test: `perpetrator/tests/detectors/test_context_corruption.py`
- Regenerate: `research/week5/golden/detector_snapshot.json`

**Interfaces:** no new public interface — `ContextCorruptionDetector.detect()`'s candidacy predicate changes internally.

**This is the task's hard gate.** The predicate change must be shown to not manufacture noise on Corpus v1 before anything downstream (3.4 onward) depends on it. Do not skip straight to implementation — the measurement script comes first, exactly like Task 2's D3 gate.

- [ ] **Step 1: Capture the BEFORE golden snapshot (already exists)**

Confirm it's current:

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Expected: `MATCH` (Task 3.2 left it unchanged). This is the BEFORE state for this task's diff.

- [ ] **Step 2: Write the measurement script**

Create `research/week5/measure_candidacy_extension.py`:

```python
"""Task 3.3 hard gate: does extending D2's candidacy predicate to also fire
on bool(lost_spans) -- mirroring the existing bool(lost_fields) exemption --
introduce NEW corruption candidates on Corpus v1 traces where none existed
before, and are they genuine loss or noise?

Runs BOTH predicates (old: fraction<threshold or lost_fields; new: + lost_spans)
against all 14 Corpus v1 traces and reports the diff per trace, plus the
lost_spans content of every newly-introduced candidate for eye review.
"""
from __future__ import annotations

from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors.context_corruption import ContextCorruptionDetector
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.models import Event

CORPUS = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus"


class _OldPredicateDetector(ContextCorruptionDetector):
    """Same detect() logic, old candidacy predicate (no lost_spans OR-clause) --
    a frozen copy of pre-Task-3.3 behavior for the diff, not a production class."""

    def detect(self, graph):
        import networkx as nx
        from perpetrator.detectors.context_corruption import _find_downstream_failure
        from perpetrator.graph import path_confidence
        from perpetrator.models import Evidence, RootCauseHypothesis

        events = list(graph.events_by_id.values())
        weak_handoffs = extract_handoffs(events, text_similarity_threshold=self.weak_match_threshold)
        hypotheses = []
        for h in weak_handoffs:
            if h.loss_report.truncated_at_capture_involved:
                continue
            lossy = h.loss_report.fraction_transferred < self.loss_threshold or bool(h.loss_report.lost_fields)
            if not lossy or h.to_event_id not in graph.graph:
                continue
            failure = _find_downstream_failure(graph, h.to_event_id)
            if failure is None:
                continue
            path = nx.shortest_path(graph.graph, h.to_event_id, failure.id)
            chain_confidence = path_confidence(graph, path)
            if chain_confidence is None:
                continue
            hypotheses.append((h.from_event_id, h.to_event_id, h.loss_report.lost_spans))
        return hypotheses


def _candidate_pairs(graph, threshold) -> set[tuple[str, str]]:
    det = ContextCorruptionDetector(loss_threshold=threshold)
    return {tuple(h.chain[:2]) for h in det.detect(graph)}


def main() -> None:
    for trace in sorted(CORPUS.glob("week2-*.json")):
        events = parse_trace_file(trace).events
        events = apply_outcome_policy(events, noob_outcome_policy)
        events = apply_transfer_policy(events, langgraph_transfer_policy)
        graph = build_graph(events, extract_handoffs(events))

        new_pairs = _candidate_pairs(graph, ContextCorruptionDetector().loss_threshold)
        old_det = _OldPredicateDetector()
        old_pairs = {(fid, tid) for fid, tid, _ in old_det.detect(graph)}
        by_pair_spans = {(fid, tid): spans for fid, tid, spans in old_det.detect(graph)}

        introduced = new_pairs - old_pairs
        print(f"{trace.name}: old={len(old_pairs)} new={len(new_pairs)} introduced={len(introduced)}")
        for pair in introduced:
            # re-fetch lost_spans for the introduced pair from a fresh extraction pass
            events_by_id = graph.events_by_id
            spans = by_pair_spans.get(pair, [])
            for s in spans[:3]:
                print(f"    INTRODUCED {pair}: {s[:200]!r}")


if __name__ == "__main__":
    main()
```

**Note for the implementer:** this script is a starting point for the measurement, not a rigid contract — if `_OldPredicateDetector`'s duplication of `detect()` logic drifts from the real method as you implement Step 3 below (e.g. the real method's exact internals differ from what's sketched here), fix the duplication to match rather than let it silently diverge; the whole point is an accurate old-vs-new diff.

- [ ] **Step 3: Extend the candidacy predicate**

In `perpetrator/src/perpetrator/detectors/context_corruption.py`, change line 79:

```python
            lossy = h.loss_report.fraction_transferred < self.loss_threshold or bool(h.loss_report.lost_fields) or bool(h.loss_report.lost_spans)
```

Update the class docstring's "more than loss_threshold of source content lost, or specific structured fields lost" line to also mention `lost_spans` (text-mode's equivalent structural signal), and add a short note explaining the exemption mirrors `lost_fields`: a single lost fact is significant *because* it was lost, not because of what fraction of the total it represents (spec point: "величина порчи семантична, не лексический процент").

- [ ] **Step 4: Run the measurement**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/measure_candidacy_extension.py | tee ../research/week5/candidacy-extension-output.txt
```

- [ ] **Step 5: SHOW THE CONTROLLER THE MEASUREMENT — do not narrow the predicate unilaterally**

Present the raw output: per-trace old/new candidate counts, and every introduced candidate's `lost_spans` content. Two branches:

- **Zero introduced candidates, or all introduced candidates are genuine loss on eye review:** proceed to Step 6.
- **Any introduced candidate is noise** (boilerplate fragment, formatting artifact, routine harmless truncation): **stop and show the controller before narrowing.** Do not pick a narrowing rule (e.g. a minimum `lost_spans` length) unilaterally — present the noisy example(s) and let the controller decide the narrowing shape, then implement it, re-run this step, and re-present until clean.

- [ ] **Step 6: Negative control check**

Confirm at least one Corpus v1 trace with a clean (non-corrupted) handoff shows zero introduced candidates and, for that trace's non-lossy handoffs, `lost_spans == []`. Add this as an explicit assertion in a new test (Step 8) rather than only checking it by eye in the script output.

- [ ] **Step 7: Regenerate the golden snapshot and inspect the diff deliberately**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check   # expect DIFFER
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py
git diff --stat research/week5/golden/detector_snapshot.json
```
Read the diff: every new entry must correspond to a candidate you already reviewed by eye in Step 5 as genuine. Nothing should move in `loop_findings` (D1 is untouched by this task).

- [ ] **Step 8: Write the tests**

Add to `perpetrator/tests/detectors/test_context_corruption.py` (matching the file's existing fixture style):

```python
def test_d2_candidacy_fires_on_lost_spans_alone_even_with_high_fraction():
    # A single lost fact out of many can carry fraction_transferred well
    # above loss_threshold (0.5) -- lost_spans must still grant candidacy,
    # mirroring the existing bool(lost_fields) exemption for structured mode.
    graph = _graph_with_high_fraction_but_nonempty_lost_spans_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert hypotheses, "a non-empty lost_spans must grant candidacy regardless of fraction_transferred"


def test_d2_negative_control_stays_clean_with_extended_predicate():
    # A handoff with NO loss (lost_spans empty, fraction=1.0) must not become
    # a candidate just because the predicate grew a third OR-clause.
    graph = _graph_with_lossless_handoff_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert not hypotheses
```

(Build the two fixture graphs following the file's existing helper conventions — read the file first to match its established `_graph_with_*` helper style rather than introducing a new one.)

- [ ] **Step 9: Run the full suite**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `127 passed, 1 skipped` (125 + 2 new).

- [ ] **Step 10: Write the gate document**

Create `research/week5/task3-candidacy-extension-gate.md`: the question (does `bool(lost_spans)` introduce noise on Corpus v1); the measured before/after candidate counts per trace; every introduced candidate's `lost_spans` content and its eye-review verdict (genuine/noise); any narrowing applied and why (or "none needed"); the negative-control result; the conclusion that the predicate extension is safe to build on.

- [ ] **Step 11: Commit**

```bash
git add perpetrator/src/perpetrator/detectors/context_corruption.py perpetrator/tests/detectors/test_context_corruption.py research/week5/measure_candidacy_extension.py research/week5/candidacy-extension-output.txt research/week5/task3-candidacy-extension-gate.md research/week5/golden/detector_snapshot.json
git commit -m "feat(D2): candidacy predicate fires on lost_spans, mirroring the existing lost_fields exemption

Declared behavior change, gated on a corpus-wide measurement
(research/week5/task3-candidacy-extension-gate.md): a single lost fact is
significant because it was lost, not because of the fraction it represents.
Golden snapshot regenerated; every introduced candidate reviewed by eye."
```

---

# TASK 3.4 — D2 evidence cites lost content

**Files:**
- Modify: `perpetrator/src/perpetrator/detectors/context_corruption.py`
- Test: `perpetrator/tests/detectors/test_context_corruption.py`
- Regenerate: `research/week5/golden/detector_snapshot.json`

**Interfaces:**
- Produces: each `context_corruption` hypothesis carries an additional `Evidence(event_id=<from>, field="lost_content", quote=<lost material>)` when there is lost material to cite.

**Why it's a fix, not a hack:** D2's claim is *"this handoff lost content, and a failure followed"* — but its evidence has always cited `carried_content` (what successfully transferred), never the loss itself. A reader cannot verify the claim from evidence that shows the opposite of what's being claimed. Closing it also hands the judge (Task 3.6) exactly the material it needs.

- [ ] **Step 1: Write the failing test**

Add to `perpetrator/tests/detectors/test_context_corruption.py`:

```python
def test_d2_evidence_cites_what_was_lost_not_only_what_was_carried():
    graph = _graph_with_lossy_handoff_reaching_a_failure()

    hypotheses = ContextCorruptionDetector().detect(graph)

    assert hypotheses
    fields = {e.field for h in hypotheses for e in h.evidence}
    assert "lost_content" in fields, "D2 must cite the lost material it is accusing"
```

- [ ] **Step 2: Run it to verify it fails**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/detectors/test_context_corruption.py -q
```
Expected: FAIL — `'lost_content' not in {'outputs', 'outcome'}`.

- [ ] **Step 3: Emit the evidence**

In `context_corruption.py`'s `detect()`, build the lost material and append one `Evidence` before constructing `RootCauseHypothesis`:

```python
            lost_material = "; ".join(h.loss_report.lost_fields + h.loss_report.lost_spans)
            evidence = [
                Evidence(event_id=h.from_event_id, quote=h.carried_content[:300], field="outputs"),
                Evidence(event_id=failure.id, quote=f"status={failure.status} outcome={failure.outcome}", field=failure_signal),
            ]
            if lost_material:
                # D2 accuses a LOSS; evidence showing only what transferred cannot
                # substantiate that accusation (spec 3.4). This is also the exact
                # material the --deep judge (spec 3.3) reasons over -- it compares
                # the semantics of what was lost against what downstream failed on,
                # so it must be carried on the hypothesis, not re-derived.
                evidence.append(Evidence(event_id=h.from_event_id, quote=lost_material[:2000], field="lost_content"))
```

Pass `evidence=evidence` to the `RootCauseHypothesis(...)` call (replacing the previous inline `evidence=[...]` list).

- [ ] **Step 4: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `128 passed, 1 skipped`.

- [ ] **Step 5: Regenerate the snapshot and inspect the diff deliberately**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check   # expect DIFFER
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py
git diff --stat research/week5/golden/detector_snapshot.json
```
**Verify by reading the diff that ONLY `evidence` arrays grew** — no `chain`, `confidence`, or `failure_type` may move. If any of those changed, this task did more than it claimed: stop.

- [ ] **Step 6: Commit**

```bash
git add perpetrator/src/perpetrator/detectors/context_corruption.py perpetrator/tests/detectors/test_context_corruption.py research/week5/golden/detector_snapshot.json
git commit -m "fix(D2): cite the lost content, not only the carried content

D2 accuses a loss while its evidence showed what transferred -- a reader
couldn't verify the claim from it (spec 3.4). Declared behavior change:
snapshot regenerated, evidence arrays only; chains/confidences unmoved."
```

---

# TASK 3.5 — Checker-outcome signal + leak-proof LLM `checker_node` — GATE

**Files:**
- Create: `perpetrator/src/perpetrator/adapters/chain_inject.py`, `perpetrator/tests/adapters/test_chain_inject_policy.py`
- Create: `research/week5/langgraph_chain_inject_live.py`, `research/week5/checker_differential_live.py`, `research/week5/checker-differential-live.md`

**Interfaces:**
- Produces: `chain_inject_outcome_policy(event: Event) -> Literal["success", "failure"] | None`

**This task's hard gate:** the live differential (Step 5 below) must show, verbatim and grep-verified, that the injection run's failure text never names "F4" or "beryllium" — across multiple runs, since the LLM is stochastic. Task 3.7 (the judge) must not run until this reads clean.

- [ ] **Step 1: Write the outcome policy and its test**

Create `perpetrator/tests/adapters/test_chain_inject_policy.py`:

```python
from datetime import datetime, timezone

from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.models import Event, EventKind, Payload, PayloadMessage


def _checker_event(output_json: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id="e1", trace_id="t1", parent_id=None, agent="checker", kind=EventKind.DECISION,
        t_start=t, t_end=t,
        inputs=Payload(), outputs=Payload(messages=[PayloadMessage(role="state", content=output_json, is_json=True)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_recognizes_pass_verdict_as_success():
    event = _checker_event('{"verdict": "PASS", "explanation": "optical section is complete"}')
    assert chain_inject_outcome_policy(event) == "success"


def test_recognizes_fail_verdict_as_failure():
    event = _checker_event('{"verdict": "FAIL", "explanation": "optical path material not specified"}')
    assert chain_inject_outcome_policy(event) == "failure"


def test_returns_none_for_non_checker_agent():
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    event = Event(
        id="e2", trace_id="t1", parent_id=None, agent="writer", kind=EventKind.DECISION,
        t_start=t, t_end=t, inputs=Payload(),
        outputs=Payload(messages=[PayloadMessage(role="state", content='{"verdict": "FAIL"}', is_json=True)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert chain_inject_outcome_policy(event) is None


def test_returns_none_for_unrecognized_verdict_value():
    event = _checker_event('{"verdict": "MAYBE"}')
    assert chain_inject_outcome_policy(event) is None


def test_returns_none_when_output_is_not_json():
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    event = Event(
        id="e3", trace_id="t1", parent_id=None, agent="checker", kind=EventKind.DECISION,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert chain_inject_outcome_policy(event) is None
```

- [ ] **Step 2: Run to verify failure**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/adapters/test_chain_inject_policy.py -q
```
Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.adapters.chain_inject'`.

- [ ] **Step 3: Implement the policy**

Create `perpetrator/src/perpetrator/adapters/chain_inject.py`:

```python
from __future__ import annotations

import json
from typing import Literal

from perpetrator.models import Event


def chain_inject_outcome_policy(event: Event) -> Literal["success", "failure"] | None:
    """Substrate-specific adapter for research/week5/langgraph_chain_inject_live.py
    (spec 3.6's addressed-injection judge substrate) -- NOT a generic
    mechanism, mirrors perpetrator.adapters.noob.noob_outcome_policy's
    pattern exactly: gate on a fixed, code-emitted marker string, never on
    interpreted LLM content.

    checker_node's own Python wrapper parses the LLM's free-text completeness
    review into a fixed "PASS"/"FAIL" string BEFORE returning -- this policy
    reads that deterministic marker (event.outputs' "verdict" field), never
    the LLM's natural-language explanation. The explanation is read
    separately by the --deep judge's failure_description (Task 3.7); this
    policy's only job is the binary success/failure signal D2 needs to find
    a downstream failure at all.

    Returns None for every other event or shape it doesn't recognize -- this
    policy only knows ONE substrate's ONE marker convention."""
    if event.agent != "checker":
        return None
    json_message = next((m for m in event.outputs.messages if m.is_json), None)
    if json_message is None:
        return None
    try:
        decoded = json.loads(json_message.content)
    except json.JSONDecodeError:
        return None
    verdict = decoded.get("verdict")
    if verdict == "PASS":
        return "success"
    if verdict == "FAIL":
        return "failure"
    return None
```

- [ ] **Step 4: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/adapters/test_chain_inject_policy.py -q
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: 5 passed for the policy file; `133 passed, 1 skipped` overall (128 + 5).

- [ ] **Step 5: Commit the policy**

```bash
git add perpetrator/src/perpetrator/adapters/chain_inject.py perpetrator/tests/adapters/test_chain_inject_policy.py
git commit -m "feat(adapters): chain_inject_outcome_policy for the addressed-injection judge substrate

Same reliability pattern as noob_outcome_policy: gate on a fixed marker the
code itself emits, never on interpreted LLM content."
```

- [ ] **Step 6: Write the LLM checker_node stand**

Create `research/week5/langgraph_chain_inject_live.py` (a new file — the original `langgraph_chain_inject.py` stays untouched as the deterministic mechanism-proof artifact; this is the leak-proof, judge-ready variant):

```python
"""Live-checker variant of langgraph_chain_inject.py (spec 3.6's addressed-
injection substrate): checker_node is a REAL nemotron call instead of the
deterministic preserved() ground-truth oracle, whose output literally named
the cut fact ("FAIL missing=['F4']") and would have handed the --deep judge
the answer by string match -- defeating the semantic test the judge exists
for (research/week5/langgraph_differential.py's own conclusion).

checker_node's prompt is a GENERAL documentation-completeness review -- it
asks whether the draft's optical-system section fully specifies component
materials, and NEVER sees the fact list (facts.py) or the word "beryllium".
It is structurally unable to name content it never received, not merely
instructed not to.

Run (NoOB venv; NVIDIA_API_KEY required in the environment):
    "/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_chain_inject_live.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Literal

from google.protobuf.json_format import MessageToJson
from langchain_openai import ChatOpenAI
from langgraph.graph import START, StateGraph
from langgraph.types import Command
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.instrumentation.langchain import LangchainInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from typing_extensions import TypedDict

sys.path.insert(0, str(Path(__file__).parent))
from facts import FACTS, preserved  # noqa: E402

OUT = Path(__file__).parent / "langgraph_chain_inject_live_trace.json"
INJECT_FACT_ID = "F4"
_FACT_BY_ID = {f["id"]: f for f in FACTS}
_FULL_DRAFT = "\n".join(f"- {f['text']}" for f in FACTS)
_MARKER_RE = re.compile(r"COMPLETENESS:\s*(PASS|FAIL)\s*$", re.IGNORECASE | re.MULTILINE)

_CHECKER_PROMPT = """You are a technical documentation reviewer checking a product \
specification draft for completeness.

Read the draft below and assess whether it fully and specifically describes \
the device's OPTICAL SYSTEM, including what material any key optical \
component (such as a lens or prism) is made from.

Do not evaluate any other section. If the optical system section is present \
but does not specify the material of a key optical component, that is a \
completeness failure.

DRAFT:
{draft}

Write one or two sentences describing what you found, in your own words, \
then end your response with EXACTLY one final line reading either:
COMPLETENESS: PASS
or
COMPLETENESS: FAIL"""


def drop_fact(draft: str, fact_id: str) -> str:
    target = _FACT_BY_ID[fact_id]["text"]
    return "\n".join(line for line in draft.splitlines() if line.strip() != f"- {target}")


def parse_completeness(response_text: str) -> Literal["PASS", "FAIL"] | None:
    """The ONLY thing this parses is the fixed final-line marker -- never the
    free text. A response without a parseable marker is an honest 'no
    verdict', not a guessed one."""
    match = _MARKER_RE.search(response_text)
    return match.group(1).upper() if match else None  # type: ignore[return-value]


class State(TypedDict):
    draft: str
    verdict: str
    explanation: str


def researcher_node(state: State) -> Command[Literal["writer_node"]]:
    return Command(goto="writer_node", update={"draft": _FULL_DRAFT})


def writer_node(state: State) -> Command[Literal["checker_node"]]:
    held = state["draft"]
    assert preserved(held)[INJECT_FACT_ID] is True, "writer must hold F4 before the cut"
    forwarded = drop_fact(held, INJECT_FACT_ID)
    got = preserved(forwarded)
    assert got[INJECT_FACT_ID] is False, "injection must remove F4"
    assert all(got[fid] for fid in got if fid != INJECT_FACT_ID), "injection must remove ONLY F4"
    return Command(goto="checker_node", update={"draft": forwarded})


def checker_node(state: State) -> dict:
    llm = ChatOpenAI(
        model="nvidia/llama-3.3-nemotron-super-49b-v1.5",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key=os.environ["NVIDIA_API_KEY"],
        temperature=0.6,  # NVIDIA's recommended non-zero setting for this reasoning model
        top_p=0.95,
        max_tokens=1024,
    )
    response = llm.invoke(_CHECKER_PROMPT.format(draft=state["draft"])).content
    verdict = parse_completeness(response)
    if verdict is None:
        verdict = "FAIL"  # unparseable response is treated as a failure to produce a verdict, not silently dropped
    return {"verdict": verdict, "explanation": response}


def build_graph():
    builder = StateGraph(State)
    builder.add_node("researcher_node", researcher_node)
    builder.add_node("writer_node", writer_node)
    builder.add_node("checker_node", checker_node)
    builder.add_edge(START, "researcher_node")
    return builder.compile()


class FileOTLPExporter(SpanExporter):
    def __init__(self, path: Path):
        self.path = path
        self.path.write_text("", encoding="utf-8")

    def export(self, spans) -> SpanExportResult:
        obj = json.loads(MessageToJson(encode_spans(spans)))
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def main() -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": "langgraph-chain-inject-live"}))
    provider.add_span_processor(SimpleSpanProcessor(FileOTLPExporter(OUT)))
    trace.set_tracer_provider(provider)
    LangchainInstrumentor().instrument()

    result = build_graph().invoke({"draft": "", "verdict": "", "explanation": ""})

    provider.shutdown()
    print("injected fact:", INJECT_FACT_ID, "=", _FACT_BY_ID[INJECT_FACT_ID]["text"])
    print("checker verdict:", result["verdict"])
    print("checker explanation:", result["explanation"])
    leaked = "beryllium" in result["explanation"].lower() or "f4" in result["explanation"].lower()
    print("LEAK CHECK:", "FAIL -- explanation names the cut fact" if leaked else "clean -- no leak")
    print(f"trace written -> {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
```

- [ ] **Step 7: Write the live differential re-verification script**

Create `research/week5/checker_differential_live.py`:

```python
"""Live re-verification of langgraph_differential.py's causal-attribution
differential, through the LLM checker_node (langgraph_chain_inject_live.py)
instead of the deterministic preserved() oracle. Runs control and injection
MULTIPLE times each (nemotron is stochastic) and grep-verifies every run's
explanation for a leak of "F4"/"beryllium" -- Task 3.5's hard gate.

Run (NoOB venv; NVIDIA_API_KEY required):
    "/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/checker_differential_live.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from facts import FACTS  # noqa: E402
from langgraph_chain_inject_live import checker_node, drop_fact  # noqa: E402

INJECT_FACT_ID = "F4"
_FULL = "\n".join(f"- {f['text']}" for f in FACTS)
RUNS_PER_CONDITION = 3


def _leaks(text: str) -> bool:
    lowered = text.lower()
    return "beryllium" in lowered or "f4" in lowered


def main() -> None:
    control_results = []
    injection_results = []

    for i in range(RUNS_PER_CONDITION):
        result = checker_node({"draft": _FULL, "verdict": "", "explanation": ""})
        control_results.append(result)
        print(f"CONTROL run {i+1}: verdict={result['verdict']} leak={_leaks(result['explanation'])}")
        print(f"  explanation: {result['explanation']!r}")

    injected_draft = drop_fact(_FULL, INJECT_FACT_ID)
    for i in range(RUNS_PER_CONDITION):
        result = checker_node({"draft": injected_draft, "verdict": "", "explanation": ""})
        injection_results.append(result)
        print(f"INJECTION run {i+1}: verdict={result['verdict']} leak={_leaks(result['explanation'])}")
        print(f"  explanation: {result['explanation']!r}")

    control_clean = all(r["verdict"] == "PASS" and not _leaks(r["explanation"]) for r in control_results)
    injection_clean_fail = all(r["verdict"] == "FAIL" for r in injection_results)
    injection_no_leak = all(not _leaks(r["explanation"]) for r in injection_results)

    print()
    print(f"control all PASS, no leak:      {control_clean}")
    print(f"injection all FAIL:              {injection_clean_fail}")
    print(f"injection explanations no leak:  {injection_no_leak}")
    print()
    verdict = "CLEAN" if (control_clean and injection_clean_fail and injection_no_leak) else "NOT CLEAN"
    print(f"GATE: {verdict}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 8: Confirm the key is available, then run both scripts**

```bash
"/c/workspace/Project NoOB/.venv/Scripts/python.exe" -c "import os; print('NVIDIA_API_KEY set:', bool(os.environ.get('NVIDIA_API_KEY')))"
```
If `False`: ask the controller to run the scripts themselves via `! <command>` in a shell where the key is loaded. Never read `.env` to work around this.

```bash
"/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_chain_inject_live.py
"/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/checker_differential_live.py 2>&1 | tee research/week5/checker-differential-output.txt
```

- [ ] **Step 9: SHOW THE CONTROLLER THE LIVE DIFFERENTIAL — this is the gate**

Present the verbatim output: all 6 runs' verdicts and full explanation text, and the three boolean checks. Classify:

- **`GATE: CLEAN`:** proceed to Step 10.
- **`GATE: NOT CLEAN`, control not always PASS or injection not always FAIL:** the completeness rubric needs tightening (be more specific about "material" without naming any fact) — revise `_CHECKER_PROMPT` in `langgraph_chain_inject_live.py`, re-run Step 8, re-present. Never tighten by naming the fact/material — that reopens the leak.
- **`GATE: NOT CLEAN`, a leak detected in any explanation:** the prompt is implicitly leading the model to guess specifics — broaden the rubric's wording (less specific than "material," e.g. just "component specification") and re-run. This is the one failure mode that must never be worked around by accepting the leak.

- [ ] **Step 10: Confirm D2's upstream view is unchanged by the checker swap (measured, not assumed)**

```bash
cd perpetrator && .venv/Scripts/python.exe - << 'PY'
import sys; sys.path.insert(0, "src")
from pathlib import Path
from perpetrator.extraction import extract_handoffs
from perpetrator.ingest import parse_trace_file

old = {(h.from_event_id, h.to_event_id): h.loss_report.fraction_transferred
       for h in extract_handoffs(parse_trace_file(Path("../research/week5/langgraph_chain_inject_trace.json")).events, text_similarity_threshold=0.15)}
new = {(h.from_event_id, h.to_event_id): h.loss_report.fraction_transferred
       for h in extract_handoffs(parse_trace_file(Path("../research/week5/langgraph_chain_inject_live_trace.json")).events, text_similarity_threshold=0.15)}
print("deterministic-checker trace pairs:", old)
print("LLM-checker trace pairs:          ", new)
PY
```
Expected: the `researcher`/`writer` events' own IDs will differ between the two trace files (different capture runs), but the *shape* — a `researcher→checker`-style pair at `fraction≈0.951` and a `writer→checker` pair at `fraction=1.000` — must match. If it doesn't, investigate before proceeding; the checker swap must not have changed what D2 sees upstream.

- [ ] **Step 11: Write the gate document**

Create `research/week5/checker-differential-live.md`: the prompt used; all 6 runs' verbatim verdicts and explanations; the three clean/leak checks; the Step 10 upstream-consistency confirmation; the conclusion that the judge (Task 3.7) may proceed.

- [ ] **Step 12: Commit**

```bash
git add research/week5/langgraph_chain_inject_live.py research/week5/checker_differential_live.py research/week5/checker-differential-output.txt research/week5/checker-differential-live.md research/week5/langgraph_chain_inject_live_trace.json
git commit -m "feat(deep): leak-proof LLM checker_node for the addressed-injection judge substrate

Replaces the deterministic preserved() oracle (whose output named the cut
fact) with a real nemotron completeness review that never sees the fact
list -- structurally unable to leak, not merely instructed not to. Live
differential re-verified across 3 runs each of control/injection, grep-
checked clean (research/week5/checker-differential-live.md)."
```

---

# TASK 3.6 — Judge core (offline)

**Files:**
- Create: `perpetrator/src/perpetrator/deep/__init__.py`, `perpetrator/src/perpetrator/deep/prompt.py`, `perpetrator/src/perpetrator/deep/judge.py`
- Modify: `perpetrator/src/perpetrator/models.py` (verdict models)
- Test: `perpetrator/tests/deep/__init__.py`, `perpetrator/tests/deep/test_prompt.py`, `perpetrator/tests/deep/test_judge.py`

**Interfaces:**
- Consumes: `MergeResult.corruption_candidates`, `RootCauseHypothesis` (with `Evidence(field="lost_content")` from Task 3.4)
- Produces:
  - `JudgedCandidate(candidate_id: str, rank: int, semantic_relevance: float, reasoning: str)`
  - `JudgeVerdict(ranked: list[JudgedCandidate], decisive: bool, abstention_reason: str | None, model: str, cached: bool)`
  - `class JudgeClient(Protocol): def complete(self, prompt: str) -> str: ...`
  - `build_judge_prompt(candidates: list[RootCauseHypothesis], failure_description: str) -> str`
  - `candidate_id(candidate: RootCauseHypothesis) -> str`
  - `lost_content_of(candidate: RootCauseHypothesis) -> str`
  - `judge_candidates(candidates: list[RootCauseHypothesis], failure_description: str, client: JudgeClient, cache: dict[str, str] | None = None, model: str = "") -> JudgeVerdict`

**This design is substrate-agnostic — unaffected by everything in Tasks 3.1-3.5.** Ranking is the primitive; `decisive=True` is the judge's own explicit assertion that rank 1 stands alone. Token economy holds by construction: D2 (Task 3.3) only emits candidates whose handoff causally reaches a downstream failure, so the judge needs no second filter. The judge is called once per candidate SET, not per candidate — the cache key hashes the whole request's payload material (a documented generalization of spec 3.3's per-pair caching).

- [ ] **Step 1: Write the failing prompt test**

Create `perpetrator/tests/deep/__init__.py` (empty) and `perpetrator/tests/deep/test_prompt.py`:

```python
from perpetrator.deep.prompt import build_judge_prompt
from perpetrator.models import Evidence, RootCauseHypothesis


def _candidate(cid: str, lost: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=[f"{cid}_from", f"{cid}_to", "fail"],
        failure_type="context_corruption",
        confidence=0.5,
        narrative=f"handoff {cid}",
        evidence=[
            Evidence(event_id=f"{cid}_from", quote="carried stuff", field="outputs"),
            Evidence(event_id=f"{cid}_from", quote=lost, field="lost_content"),
            Evidence(event_id="fail", quote="status=ok outcome=failure", field="outcome"),
        ],
        detector="context_corruption",
    )


def test_prompt_contains_every_candidates_lost_content_and_a_stable_id():
    candidates = [_candidate("c1", "AUTH SPEC: bearer tokens required"), _candidate("c2", "COLOR: buttons are blue")]

    prompt = build_judge_prompt(candidates, failure_description="QA: optical section incomplete, material unspecified")

    assert "AUTH SPEC: bearer tokens required" in prompt
    assert "COLOR: buttons are blue" in prompt
    assert "c1_from" in prompt and "c2_from" in prompt
    assert "optical section incomplete" in prompt


def test_prompt_is_deterministic_for_the_same_input():
    candidates = [_candidate("c1", "x" * 30), _candidate("c2", "y" * 30)]
    assert build_judge_prompt(candidates, failure_description="f") == build_judge_prompt(candidates, failure_description="f")


def test_prompt_permits_an_ambiguous_answer():
    prompt = build_judge_prompt([_candidate("c1", "z" * 30)], failure_description="f")
    assert "decisive" in prompt
```

- [ ] **Step 2: Run to verify failure**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/deep/test_prompt.py -q
```
Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.deep'`.

- [ ] **Step 3: Implement the prompt builder**

Create `perpetrator/src/perpetrator/deep/__init__.py`:

```python
"""The --deep semantic layer (spec 3.3 / 4.5): an LLM judge that picks among
D2's deterministic corruption candidates by MEANING.

Nothing in this package is imported by the default analysis path. `perp
analyze` without --deep performs zero network calls (spec 4.8) -- enforced by
tests/deep/test_offline_by_default.py, not by convention.
"""
```

Create `perpetrator/src/perpetrator/deep/prompt.py`:

```python
from __future__ import annotations

from perpetrator.models import RootCauseHypothesis

_CANDIDATE_ID_FIELD = "lost_content"

_INSTRUCTIONS = """You are analyzing a failure in a multi-agent LLM pipeline.

One agent's output was passed to another agent, but part of the content did not
survive the handoff. Several such lossy handoffs happened. Most of them are
harmless: agents legitimately pass different subsets of context to different
recipients. At most one of them explains the downstream failure.

Your job: decide which lost content, IF ANY, semantically explains the failure.
Compare the MEANING of what was lost against what the downstream step actually
failed on. Do not reason about how much was lost, or how far apart the steps
are -- only about whether the missing meaning is what the failure is about.

THE DOWNSTREAM FAILURE:
{failure}

THE CANDIDATES (content that was lost in each handoff):
{candidates}

Answer with a single JSON object and nothing else:
{{
  "ranked": [
    {{"candidate_id": "<id>", "rank": 1, "semantic_relevance": 0.0-1.0, "reasoning": "<one sentence>"}}
  ],
  "decisive": true|false,
  "abstention_reason": "<why you cannot isolate one, or null>"
}}

Rank every candidate. Set "decisive": true ONLY if exactly one candidate
genuinely explains the failure and the others plainly do not. If several are
equally plausible, or none clearly explains it, set "decisive": false and say
why in "abstention_reason". Declining to name a culprit is a legitimate,
useful answer -- an invented one is not."""


def candidate_id(candidate: RootCauseHypothesis) -> str:
    """Stable identifier for a candidate: the handoff's source->target event
    pair, exactly what chain[0]/chain[1] hold for every D2 hypothesis
    (context_corruption.py builds chain = [from] + path_from_to)."""
    return f"{candidate.chain[0]}->{candidate.chain[1]}"


def lost_content_of(candidate: RootCauseHypothesis) -> str:
    """The material D2 cited as lost (Task 3.4's Evidence field)."""
    return " ".join(e.quote for e in candidate.evidence if e.field == _CANDIDATE_ID_FIELD)


def build_judge_prompt(candidates: list[RootCauseHypothesis], failure_description: str) -> str:
    """Pure, deterministic, offline. No network, no client, no I/O -- so the
    substance of the judge (what it is actually asked) is testable without
    touching a provider."""
    blocks = []
    for candidate in candidates:
        blocks.append(
            f"--- candidate_id: {candidate_id(candidate)}\n"
            f"lost content:\n{lost_content_of(candidate) or '(nothing recorded)'}\n"
        )
    return _INSTRUCTIONS.format(failure=failure_description, candidates="\n".join(blocks))
```

- [ ] **Step 4: Run the prompt tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/deep/test_prompt.py -q
```
Expected: 3 passed.

- [ ] **Step 5: Write the failing judge test (fake client — no network)**

Create `perpetrator/tests/deep/test_judge.py`:

```python
import json

from perpetrator.deep.judge import judge_candidates
from perpetrator.models import Evidence, RootCauseHypothesis


class FakeClient:
    def __init__(self, response: str):
        self.response = response
        self.calls = 0

    def complete(self, prompt: str) -> str:
        self.calls += 1
        return self.response


def _candidate(cid: str, lost: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=[f"{cid}_from", f"{cid}_to", "fail"], failure_type="context_corruption",
        confidence=0.5, narrative="n",
        evidence=[Evidence(event_id=f"{cid}_from", quote=lost, field="lost_content")],
        detector="context_corruption",
    )


_DECISIVE = json.dumps({
    "ranked": [{"candidate_id": "c1_from->c1_to", "rank": 1, "semantic_relevance": 0.9, "reasoning": "auth was lost"},
               {"candidate_id": "c2_from->c2_to", "rank": 2, "semantic_relevance": 0.1, "reasoning": "cosmetic"}],
    "decisive": True, "abstention_reason": None,
})

_AMBIGUOUS = json.dumps({
    "ranked": [{"candidate_id": "c1_from->c1_to", "rank": 1, "semantic_relevance": 0.5, "reasoning": "maybe"},
               {"candidate_id": "c2_from->c2_to", "rank": 1, "semantic_relevance": 0.5, "reasoning": "maybe"}],
    "decisive": False, "abstention_reason": "both plausibly explain the failure",
})


def test_judge_returns_a_ranking_and_flags_a_decisive_verdict():
    candidates = [_candidate("c1", "AUTH"), _candidate("c2", "COLOR")]
    verdict = judge_candidates(candidates, "QA failed on missing auth", FakeClient(_DECISIVE))

    assert verdict.decisive is True
    assert verdict.ranked[0].candidate_id == "c1_from->c1_to"
    assert verdict.ranked[0].rank == 1


def test_judge_preserves_an_ambiguous_answer_instead_of_forcing_one_culprit():
    candidates = [_candidate("c1", "A"), _candidate("c2", "B")]
    verdict = judge_candidates(candidates, "QA failed", FakeClient(_AMBIGUOUS))

    assert verdict.decisive is False
    assert verdict.abstention_reason == "both plausibly explain the failure"
    assert len(verdict.ranked) == 2


def test_judge_caches_verdicts_by_payload_hash_and_does_not_call_twice():
    candidates = [_candidate("c1", "AUTH"), _candidate("c2", "COLOR")]
    client = FakeClient(_DECISIVE)
    cache: dict[str, str] = {}

    first = judge_candidates(candidates, "QA failed on missing auth", client, cache=cache)
    second = judge_candidates(candidates, "QA failed on missing auth", client, cache=cache)

    assert client.calls == 1
    assert first.cached is False and second.cached is True
    assert first.ranked[0].candidate_id == second.ranked[0].candidate_id


def test_judge_returns_an_empty_verdict_without_calling_the_client_when_there_are_no_candidates():
    client = FakeClient(_DECISIVE)
    verdict = judge_candidates([], "QA failed", client)
    assert verdict.ranked == []
    assert verdict.decisive is False
    assert client.calls == 0


def test_judge_does_not_crash_on_unparseable_model_output():
    verdict = judge_candidates([_candidate("c1", "A")], "f", FakeClient("I think maybe candidate one?"))
    assert verdict.ranked == []
    assert verdict.decisive is False
    assert verdict.abstention_reason is not None
```

- [ ] **Step 6: Run to verify failure**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/deep/test_judge.py -q
```
Expected: FAIL — no module `perpetrator.deep.judge`.

- [ ] **Step 7: Add the verdict models**

Append to `perpetrator/src/perpetrator/models.py`:

```python
class JudgedCandidate(BaseModel):
    """One corruption candidate as ranked by the --deep LLM judge (spec 3.3)."""

    candidate_id: str
    rank: int
    semantic_relevance: float
    reasoning: str


class JudgeVerdict(BaseModel):
    """The --deep judge's answer over D2's candidate set (spec 3.3/4.5).

    A RANKING is the primitive, and `decisive` is the flagged special case --
    not the other way round. D2 is a deterministic candidate generator
    precisely because context corruption is relative/semantic. If the judge
    cannot isolate one either, that is a real finding about the trace (the
    corruption is semantically ambiguous), and this model must be able to
    say so: decisive=False with an abstention_reason. Forcing rank 1 into
    "the answer" would re-manufacture exactly the false certainty the
    unranked corruption_candidates set (spec 4.6) exists to avoid.
    """

    ranked: list[JudgedCandidate] = []
    decisive: bool = False
    abstention_reason: str | None = None
    model: str = ""
    cached: bool = False
```

- [ ] **Step 8: Implement the judge**

Create `perpetrator/src/perpetrator/deep/judge.py`:

```python
from __future__ import annotations

import json
from typing import Protocol

import xxhash

from perpetrator.deep.prompt import build_judge_prompt
from perpetrator.models import JudgeVerdict, JudgedCandidate, RootCauseHypothesis


class JudgeClient(Protocol):
    """The judge's entire dependency on the outside world: one string in, one
    string out. Deliberately this narrow so the judge's substance (prompt,
    parsing, caching, ambiguity handling) is testable with zero network, and
    so the provider stays a reversible decision."""

    def complete(self, prompt: str) -> str: ...


def _cache_key(prompt: str) -> str:
    """Spec 3.3 caches verdicts by hash of the payload material. The judge is
    called once per candidate SET rather than per pair -- the task is
    comparative, ranking N candidates against one failure -- so the key
    hashes the whole request's payload material instead of one pair's. Same
    principle, generalized to a set; documented in spec 3.3, not implicit."""
    return xxhash.xxh64_hexdigest(prompt)


def _parse(raw: str) -> tuple[list[JudgedCandidate], bool, str | None]:
    """Parse the model's JSON answer. Anything unparseable is an honest 'no
    verdict' -- never a guessed one. Tolerates a reasoning model wrapping the
    object in prose by taking the outermost braces."""
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        return [], False, "judge returned no parseable JSON object"
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return [], False, "judge returned malformed JSON"
    try:
        ranked = [JudgedCandidate(**item) for item in data.get("ranked", [])]
    except (TypeError, ValueError):
        return [], False, "judge returned a ranking with unexpected fields"
    if not ranked:
        return [], False, data.get("abstention_reason") or "judge ranked no candidates"
    return ranked, bool(data.get("decisive", False)), data.get("abstention_reason")


def judge_candidates(
    candidates: list[RootCauseHypothesis],
    failure_description: str,
    client: JudgeClient,
    cache: dict[str, str] | None = None,
    model: str = "",
) -> JudgeVerdict:
    """Rank D2's corruption candidates by semantic relevance to the failure.

    Token economy (spec 3.3) holds by construction: D2 only emits candidates
    whose handoff causally reaches a downstream failure. Verdicts are cached
    by payload hash. Never called from the default analysis path (spec 4.8).
    """
    if not candidates:
        return JudgeVerdict(model=model)

    prompt = build_judge_prompt(candidates, failure_description)
    key = _cache_key(prompt)

    if cache is not None and key in cache:
        ranked, decisive, reason = _parse(cache[key])
        return JudgeVerdict(ranked=ranked, decisive=decisive, abstention_reason=reason, model=model, cached=True)

    raw = client.complete(prompt)
    if cache is not None:
        cache[key] = raw
    ranked, decisive, reason = _parse(raw)
    return JudgeVerdict(ranked=ranked, decisive=decisive, abstention_reason=reason, model=model, cached=False)
```

- [ ] **Step 9: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `142 passed, 1 skipped` (133 + 3 prompt + 6 judge).

- [ ] **Step 10: Commit**

```bash
git add perpetrator/src/perpetrator/deep/__init__.py perpetrator/src/perpetrator/deep/prompt.py perpetrator/src/perpetrator/deep/judge.py perpetrator/src/perpetrator/models.py perpetrator/tests/deep/
git commit -m "feat(deep): offline judge core -- prompt builder, ranking-first verdict, payload-hash cache

Ranking is the primitive; decisive is the flagged special case. Ambiguity is
representable (spec 4.5). Zero network in this commit: JudgeClient is a
Protocol, every test uses a fake. Substrate-agnostic -- unaffected by the
addressed-injection-specific work in Tasks 3.1-3.5."
```

---

# TASK 3.7 — Live gate (key required) + fixture replay + offline invariant + spec

**Files:**
- Create: `perpetrator/src/perpetrator/deep/nvidia.py`, `research/week5/probe_judge_live_chain_inject.py`, `research/week5/fixtures/chain_inject_verdict.json`, `research/week5/deep-judge-gate.md`
- Modify: `perpetrator/pyproject.toml`
- Test: `perpetrator/tests/deep/test_chain_inject_verdict.py`, `perpetrator/tests/deep/test_offline_by_default.py`
- Modify: `PERPETRATOR_SPEC.md`

**Interfaces:**
- Produces: `NvidiaJudgeClient(model: str, max_tokens: int, temperature: float)` implementing `JudgeClient`

**Secrets:** the key is read via `os.environ["NVIDIA_API_KEY"]` and never printed, logged, or written to the fixture. Do not open `.env`.

- [ ] **Step 1: Add the optional extra**

In `perpetrator/pyproject.toml`, under `[project.optional-dependencies]`, add:

```toml
deep = ["openai>=1.0"]
```

```bash
cd perpetrator && .venv/Scripts/python.exe -m pip install "openai>=1.0"
```

- [ ] **Step 2: Implement the live client**

Create `perpetrator/src/perpetrator/deep/nvidia.py`:

```python
from __future__ import annotations

import os

_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "nvidia/llama-3.3-nemotron-super-49b-v1.5"


class NvidiaJudgeClient:
    """JudgeClient against NVIDIA NIM's OpenAI-compatible endpoint -- the same
    provider and model that produced Corpus v1 and this substrate's checker
    (research/week5/langgraph_chain_inject_live.py).

    The ONLY import site of `openai` in the codebase, imported lazily inside
    __init__ so importing perpetrator.deep -- let alone the default analysis
    path -- never pulls in an HTTP stack (spec 4.8).

    max_tokens defaults high: this is a reasoning model, and its thinking
    tokens and its verdict share one budget. A truncated response would look
    exactly like "the judge failed to choose" -- a measurement artifact
    masquerading as a finding.

    Nothing here reads .env. The key comes from the environment; it is never
    logged, echoed, or persisted.
    """

    def __init__(self, model: str = DEFAULT_MODEL, max_tokens: int = 8192, temperature: float = 0.0):
        from openai import OpenAI  # lazy: keeps the default path free of an HTTP stack

        api_key = os.environ.get("NVIDIA_API_KEY")
        if not api_key:
            raise RuntimeError("NVIDIA_API_KEY is not set in the environment; --deep cannot run")
        self._client = OpenAI(base_url=_BASE_URL, api_key=api_key)
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature

    def complete(self, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        return response.choices[0].message.content or ""
```

- [ ] **Step 3: Write the probe**

Create `research/week5/probe_judge_live_chain_inject.py`:

```python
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
```

- [ ] **Step 4: Confirm the key is available, then run the probe ONCE**

```bash
cd perpetrator && .venv/Scripts/python.exe -c "import os; print('NVIDIA_API_KEY set:', bool(os.environ.get('NVIDIA_API_KEY')))"
```
If `False`: ask the controller to run it via `! <command>`. Never read `.env`.

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/probe_judge_live_chain_inject.py 2>&1 | tee ../research/week5/deep-gate-output.txt
```

- [ ] **Step 5: SHOW THE CONTROLLER THE LIVE RESULT — this is the gate**

Present the verbatim output: every D2 candidate with confidence, the checker's own failure explanation text, and the judge's full ranked output with reasoning. Your own read must go beyond `decisive=True`: does the top-ranked `reasoning` text draw a genuine conceptual connection between the lost content (optical-path material) and the failure description (an optical-completeness gap) — or is it a coincidental/shallow match? State this explicitly, not just the boolean.

Classify per the asymmetry rule:
- **Judge ranks the `researcher->checker` (or equivalent genuine) candidate first, with causally sound reasoning** → the idea works; proceed to Step 7.
- **Judge misses it, or reasoning is shallow** → **inconclusive, not refuted.** Before concluding even that, rule out two measurement artifacts: (i) truncation (reasoning ate the `max_tokens` budget — raise it, rerun); (ii) `temperature=0.0` degenerate repeat (→ try `temperature=0.6, top_p=0.95`, rerun, note in the findings that determinism then comes from the fixture, not the model). Record verbatim: "неубедительно на слабой модели, перепроверить на фронтире перед тем как хоронить `--deep`" — never "the idea failed".
- **Judge answers `decisive=False` with a coherent ambiguity reason** → a real finding in its own right; do not tune it into a single culprit.

- [ ] **Step 6: Write the gate document**

Create `research/week5/deep-judge-gate.md`: the question; the D2 candidates with confidences; the checker's failure explanation text (confirming no leak, cross-referencing Task 3.5's gate); the exact prompt sent; model/params; the verbatim verdict; the outcome classified per the asymmetry rule with your reasoning-quality assessment; note that the fixture holds nemotron's answer and may be re-recorded against a frontier model later without touching judge code.

- [ ] **Step 7: Write the fixture-replay regression test**

Create `perpetrator/tests/deep/test_chain_inject_verdict.py`:

```python
import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

ROOT = Path(__file__).resolve().parents[3]
TRACE = ROOT / "research" / "week5" / "langgraph_chain_inject_live_trace.json"
FIXTURE = ROOT / "research" / "week5" / "fixtures" / "chain_inject_verdict.json"


class RecordedClient:
    """Replays the live measurement (research/week5/deep-judge-gate.md) --
    the measurement CONSERVED, not simulated."""

    def __init__(self, raw: str):
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def test_judge_verdict_on_the_addressed_injection_trace_matches_the_recorded_live_measurement():
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, chain_inject_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events, text_similarity_threshold=0.15))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates

    assert candidates, "D2 must produce at least one candidate on this trace"

    verdict = judge_candidates(
        candidates, recorded["failure_description"], RecordedClient(recorded["raw_response"]), model=recorded["model"]
    )

    assert verdict.ranked, "the recorded verdict must parse into a ranking"
    # NOTE: replace this assertion block with whatever the live gate (Step 5)
    # actually classified -- a decisive correct pick, an inconclusive result,
    # or a coherent decisive=False. Never assert an outcome the live run did
    # not produce.
```

**Fill in the final assertion based on what Step 5/6 actually measured** — this test file is a template until the live result is known, not a placeholder in the "No Placeholders" sense: it has real, runnable code up to that point, and the plan cannot pre-write an assertion about an LLM response that doesn't exist yet.

- [ ] **Step 8: Write the offline-invariant test**

Create `perpetrator/tests/deep/test_offline_by_default.py`:

```python
"""Spec 4.8: zero network calls in the default analysis path -- a claimed
property, tested. `perp analyze` doesn't exist yet (Reporter/CLI is Week 6+),
so this asserts the invariant on the exact pipeline a future CLI will call."""
import socket
from pathlib import Path

import pytest

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

TRACE = Path(__file__).resolve().parents[3] / "research" / "week2" / "corpus" / "week2-fix-4-wordcount-inject.json"


@pytest.fixture
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the default analysis path made a network call -- spec 4.8 violated")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def test_the_default_analysis_path_makes_zero_network_calls(no_network):
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, noob_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))

    assert merged.corruption_candidates, "sanity: the pipeline really ran, it didn't no-op past the assertion"


def test_the_judge_never_leaks_into_the_default_path(no_network):
    import perpetrator.deep.judge  # noqa: F401
    import perpetrator.deep.nvidia  # noqa: F401
    import perpetrator.detectors.context_corruption as d2

    source = Path(d2.__file__).read_text(encoding="utf-8")
    assert "perpetrator.deep" not in source, "D2 must not reach into the judge -- --deep is opt-in (spec 4.8)"
```

- [ ] **Step 9: Run everything**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Expected: `145 passed, 1 skipped` (142 + 1 fixture-replay + 2 offline-invariant); snapshot `MATCH` (unchanged since Task 3.4's declared regeneration — none of Task 3.5-3.7 touches D2's Corpus-v1-facing behavior).

- [ ] **Step 10: Update the spec**

In `PERPETRATOR_SPEC.md`:
- **§3.3** (`--deep` description): promote from roadmap line to implemented, flag-gated layer. Record: ranking is the primitive, `decisive` the flagged special case (citing the live measurement's actual classification); the per-candidate-SET caching deviation stated explicitly; token economy holding by construction via D2's output; the judge's dependency being one narrow `JudgeClient` Protocol.
- **§4.5** (D2's paragraph): replace "left to a future `--deep` LLM-judge feature" with what was measured — the live result on the addressed-injection substrate, classified per the asymmetry rule, linking `research/week5/deep-judge-gate.md`.
- **§4.2 point 4:** note `lost_spans` now implements the "потерянные блоки" half (Task 3.2); `lost_sections` remains unimplemented.
- **New note near §1.8/§6:** the addressed-injection substrate is now engine-readable end to end (ingest → D2 candidate → judge verdict) — the first time all of §1.5-§1.8's domain conditions plus an actual engine read converge on one trace.
- Header: bump version, one changelog line covering Tasks 3.1-3.7.

- [ ] **Step 11: Final full run and commit**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```

```bash
git add perpetrator/src/perpetrator/deep/nvidia.py perpetrator/pyproject.toml research/week5/probe_judge_live_chain_inject.py research/week5/fixtures/chain_inject_verdict.json research/week5/deep-gate-output.txt research/week5/deep-judge-gate.md perpetrator/tests/deep/test_chain_inject_verdict.py perpetrator/tests/deep/test_offline_by_default.py PERPETRATOR_SPEC.md
git commit -m "feat(deep): live NVIDIA judge client + gate on the addressed-injection substrate, verdict recorded as fixture

First live semantic attribution on an engine-read trace: ingest row (3.1) ->
D2 candidate via the extended predicate (3.3/3.4) -> leak-proof LLM checker
(3.5) -> judge verdict, reasoning read by eye against the asymmetry rule.
Zero-network invariant tested on the full pipeline (spec 4.8, no CLI yet)."
```

---

## Out of scope this plan (do not touch)

Everything the Week 5 plan's own Global Constraints already exclude (Reporter, `--redact`, README, packaging, corpus expansion to 30+, historical storage, `perp diff`, embedding edges, merge tie-breakers, D2 `shortest_path` confidence-blindness). Additionally for Task 3: `goto`-span parsing, OpenAI Swarm or any other framework's handoff shape, any change to `Event.transfer`/D1 for this substrate.

## Known debt this plan deliberately does not pay

- **`goto`-span parsing** — measured unnecessary for this demo; revisit only if a future D1/loop check on this substrate needs addressed-edge information.
- **`lost_sections`** (true structural/markdown section detection) stays unimplemented — `lost_spans` covers the judge's need.
- **Candidacy predicate's exact narrowing shape** (if Task 3.3's measurement finds noise) is deliberately left open in this plan, pending the actual measurement — the plan specifies the protocol, not a pre-committed narrowing rule.
