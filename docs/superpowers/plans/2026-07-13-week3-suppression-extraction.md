# Week 3 — Suppression + Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Suppression (background-block classifier) and Extraction (candidate pruning + structured-mode + text-mode handoff matching) per `PERPETRATOR_SPEC.md` §4.2/§4.3, run them against Corpus v1 to establish a measured precision/recall baseline (spec §7 Week 3 DoD), and — per the controller's explicit instruction — acquire one non-NoOB "canary" trace as the very first task, held untouched until a single end-of-week generalization check.

**Architecture:** `perpetrator/src/perpetrator/suppression/frequency.py` implements a frequency/IDF-style background-block classifier operating on `Event.inputs/outputs.flat_text()`. `perpetrator/src/perpetrator/extraction/` implements candidate pruning (temporal + depth-window), structured-mode matching (decoded JSON field values, per Week 1's 37/37-field-match finding), text-mode matching (exact substring + MinHash n-gram, fixed seed), and a public `extract_handoffs()` orchestrator producing `Handoff` objects. A manually-annotated ground-truth sample from Corpus v1 (extending Week 1's `compare_handoff.py` methodology) drives the measured precision/recall baseline. The non-NoOB canary trace (CrewAI + `opentelemetry-instrumentation-crewai==0.62.1` — same openllmetry release as NoOB's instrumentation, so it parses via the existing `schema_v1` row with no new version-matrix code) is acquired in Task 1 and consumed only in Task 9 — never used to tune any threshold in between.

**Tech Stack:** Python ≥3.11, `pydantic` v2, `orjson`, `datasketch` (MinHash, fixed seed per spec §5.2), `pytest`. Canary generation (Task 1 only) uses `crewai` + `opentelemetry-instrumentation-crewai` in an isolated, throwaway environment — **never** added to `perpetrator/pyproject.toml`.

## Global Constraints

- Zero network calls in default mode for anything under `perpetrator/src/` (spec §4.8) — Suppression/Extraction never make HTTP requests. The canary's CrewAI script (Task 1) is a one-off research script outside the package, not subject to this constraint, but its own dependencies must never leak into `perpetrator/pyproject.toml`.
- No `torch`/heavy dependencies in the `perpetrator` package (spec §4.8).
- MinHash seeds fixed (spec §5.2) — `MINHASH_SEED = 42`, a named constant, used everywhere `datasketch.MinHash` is constructed.
- Block-size / depth-window / min-event-count thresholds are configurable parameters with sensible defaults, never hardcoded magic numbers inline (Week 2's plan already established this discipline for Extraction; this plan carries it through to Suppression's block size too).
- `truncated_at_capture` payloads are excluded from loss-report estimates (spec §2, §4.2 point 4) — Extraction must check this flag before computing `fraction_transferred`.
- Unknown/unmatched pairs are simply absent from the output list — never raise, never crash the whole extraction run over one bad pair (same skip-with-warning discipline as Ingest, spec §2).
- Every new pydantic model (`Handoff`, `LossReport`) follows the existing `Event`/`Payload` style: plain `BaseModel`, versioned by virtue of being part of the public JSON contract (spec §3.1).

---

### Task 1: Acquire one non-NoOB validation-canary trace

**Files:**
- Create: `research/week3/canary/pyproject.toml` (standalone — not part of the `perpetrator` package)
- Create: `research/week3/canary/crew_app.py`
- Create: `research/week3/canary/capture_canary.sh`
- Create: `research/week3/canary/README.md`

**Interfaces:**
- Produces: `research/week3/canary/foreign_trace.json` — one real OTLP trace from a framework that is **not** NoOB/LangGraph, held untouched until Task 9. Not a fixture for any unit test in this plan; not used to tune any threshold.

**Why CrewAI:** spec §3.2 explicitly names CrewAI as a framework with "явное делегирование" (explicit task dependency via `context=`) that Extraction should eventually calibrate against. `opentelemetry-instrumentation-crewai` is confirmed on PyPI at version `0.62.1` — the **same openllmetry release** already validated for NoOB's `langchain` instrumentation (`research/week1/otel-attributes.md`) — meaning the consolidated JSON schema (`gen_ai.input.messages`/`gen_ai.output.messages`/`gen_ai.system_instructions`) applies here too, and the canary should parse via the *existing* `schema_v1` row with zero new Ingest code. This is a real, independent codebase (a different agent framework, different prompt-construction code, different handoff mechanism) — a meaningful generalization test — while reusing already-validated instrumentation.

- [ ] **Step 1: Init a standalone environment (isolated from `perpetrator`'s own deps)**

```bash
mkdir -p "/c/workspace/Perpetrator/research/week3/canary"
cd "/c/workspace/Perpetrator/research/week3/canary"
```

`pyproject.toml`:

```toml
[project]
name = "canary-app"
version = "0.0.0"
description = "Throwaway non-NoOB trace generator for Perpetrator Week 3's validation canary — NOT part of the perpetrator package."
requires-python = ">=3.11,<3.13"
dependencies = [
    "crewai",
    "opentelemetry-instrumentation-crewai==0.62.1",
    "opentelemetry-sdk",
    "opentelemetry-exporter-otlp-proto-http",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

```bash
python -m uv sync
```

Expected: resolves cleanly. `crewai`'s exact latest version is not pinned here deliberately — let `uv` resolve it; if resolution fails on this environment's default Python, the `requires-python = ">=3.11,<3.13"` cap should steer `uv` to create a 3.12 venv (matching `perpetrator`'s own `.venv`, already confirmed to run Python 3.12.13) rather than the system's newer Python.

- [ ] **Step 2: Write `crew_app.py`**

`research/week3/canary/crew_app.py`:

```python
"""Standalone CrewAI script — Perpetrator Week 3's non-NoOB validation canary.
Two agents, two tasks with an EXPLICIT context dependency (CrewAI's own
handoff mechanism) so there is one known-real handoff to check for in Task 9.
Reads NVIDIA_API_KEY from the environment (source NoOB's .env before running:
`set -a && source "/c/workspace/Project NoOB/.env" && set +a` — never copy
the key into a file in this directory).
"""
from __future__ import annotations

import os

from crewai import LLM, Agent, Crew, Process, Task
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.crewai import CrewAIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def configure_tracing() -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": "canary-crewai"}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint="http://localhost:4318/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    CrewAIInstrumentor().instrument()


def shutdown_tracing() -> None:
    trace.get_tracer_provider().shutdown()


def main() -> None:
    os.environ.setdefault("TRACELOOP_TRACE_CONTENT", "true")
    configure_tracing()

    llm = LLM(
        model="openai/nvidia/llama-3.3-nemotron-super-49b-v1.5",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key=os.environ["NVIDIA_API_KEY"],
        temperature=0.2,
        max_tokens=2048,
    )

    researcher = Agent(
        role="Researcher",
        goal="Produce a short bullet-point list of facts about the given topic",
        backstory="A researcher who writes terse, factual bullet points.",
        llm=llm,
    )
    writer = Agent(
        role="Writer",
        goal="Turn bullet points into a short prose paragraph",
        backstory="A writer who turns bullet points into flowing prose, preserving every fact.",
        llm=llm,
    )

    research_task = Task(
        description="List 3 short bullet-point facts about the topic: {topic}",
        expected_output="3 bullet points, each one short factual sentence.",
        agent=researcher,
    )
    writing_task = Task(
        description="Write a single short paragraph (2-3 sentences) that includes every fact from the research.",
        expected_output="A short prose paragraph covering all the researched facts.",
        agent=writer,
        context=[research_task],
    )

    crew = Crew(
        agents=[researcher, writer],
        tasks=[research_task, writing_task],
        process=Process.sequential,
        verbose=True,
    )
    result = crew.kickoff(inputs={"topic": "the history of the compass"})
    print(result)

    shutdown_tracing()


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Write `capture_canary.sh` (reuses NoOB's already-running collector — same restart/healthcheck/copy discipline as `capture_run.sh`, no new infrastructure)**

`research/week3/canary/capture_canary.sh`:

```bash
#!/usr/bin/env bash
# Captures exactly one canary trace by reusing the SAME OTel Collector NoOB's
# capture_run.sh uses (same docker-compose service, same file-write path) --
# no new collector config. Same discipline: restart, healthcheck-adjacent
# wait, run, stabilize, copy.
set -uo pipefail

NOOB_ROOT="/c/workspace/Project NoOB"
TRACE_FILE="$NOOB_ROOT/output/traces/noob-traces.json"
DEST="/c/workspace/Perpetrator/research/week3/canary/foreign_trace.json"

cd "$NOOB_ROOT"
echo "== restart collector, clear trace file =="
mkdir -p output/traces
rm -f "$TRACE_FILE"
docker compose restart otel-collector
sleep 3

cd "/c/workspace/Perpetrator/research/week3/canary"
echo "== running crew_app.py (2 real LLM calls) =="
uv run python crew_app.py

echo "== waiting for trace file to stabilize =="
prev_size=-1
stable=0
for _ in $(seq 1 30); do
  size=$(wc -c < "$TRACE_FILE" 2>/dev/null || echo 0)
  if [ "$size" = "$prev_size" ] && [ "$size" != "0" ]; then
    stable=$((stable + 1))
    [ "$stable" -ge 3 ] && break
  else
    stable=0
  fi
  prev_size=$size
  sleep 1
done
if [ ! -s "$TRACE_FILE" ]; then
  echo "ABORT: $TRACE_FILE empty/missing after run." >&2
  exit 1
fi
cp "$TRACE_FILE" "$DEST"
echo "Copied canary trace to $DEST ($(wc -c < "$DEST") bytes)"
```

- [ ] **Step 4: Run it for real** (2 small LLM calls, ~1-2 minutes, negligible cost — not a full-pipeline-scale spend, no separate stop-gate needed, but note it here since it is real API spend)

```bash
cd "/c/workspace/Project NoOB" && set -a && source .env && set +a
bash "/c/workspace/Perpetrator/research/week3/canary/capture_canary.sh"
```

Expected: `foreign_trace.json` created, non-empty.

- [ ] **Step 5: Check schema compatibility for real — do NOT assume the shared openllmetry version number means an identical shape**

Same instrumentation-library release number (`0.62.1`) does not guarantee the CrewAI instrumentation emits attributes in a shape `schema_v1`'s `detect()`/`build_event()` handles correctly — different instrumented frameworks can differ in span naming, message-array structure, or omit fields NoOB's LangGraph traces always had. This must be checked empirically, right now, not assumed:

```bash
cd "/c/workspace/Perpetrator" && python -c "
from pathlib import Path
from perpetrator.ingest import parse_trace_file

result = parse_trace_file(Path('research/week3/canary/foreign_trace.json'))
print('events parsed:', len(result.events))
print('skipped:', result.skipped)
print('warnings:', result.warnings[:5])
print('agents derived:', sorted({e.agent for e in result.events if e.agent is not None}))
print('events with agent=None:', sum(1 for e in result.events if e.agent is None))
"
```

**Record the real output, do not assume the result.** Two things can independently fail even if raw `gen_ai.*` attributes are present:
1. `schema_v1.detect()`/`build_event()` might not recognize CrewAI's attribute shape at all (`events parsed: 0`) — if so, this canary needs a **new `schema_v2` row** before it's useful for anything beyond Ingest-generalization testing itself. That is a legitimate, valuable Week 3 finding on its own (Ingest's version-matrix design being exercised by a second real framework for the first time) — not a blocker to treat as a bug.
2. Even if events parse, `derive_agent`'s current default (`schema_v1.py`'s `_EXECUTE_TASK_RE`, matching `execute_task <name>_node`) is a **LangGraph-specific** span-naming convention — CrewAI has no reason to produce spans named that way, so `agent` will very likely come back `None` for every event even if parsing otherwise succeeds. This is expected, not a bug to fix now; Extraction's `prune_candidates`/matching logic doesn't require `agent` to be set (spec 3.5's general fallback is "root span of the subtree", not required here), so this doesn't block Task 9's check.

Write the real findings (not an assumption) into `research/week3/canary/README.md` in Step 6 below, phrased as an open question if it fails, a fact if it passes.

- [ ] **Step 6: Write `README.md` — report the ACTUAL Step 5 result, not an assumed one**

`research/week3/canary/README.md`:

```markdown
# Week 3 validation canary

`foreign_trace.json` — one real trace from a minimal 2-agent CrewAI script
(`crew_app.py`), instrumented with `opentelemetry-instrumentation-crewai==0.62.1`
(same openllmetry release number as NoOB's own `langchain` instrumentation).
Captured <DATE>, model `nvidia/llama-3.3-nemotron-super-49b-v1.5`.

**Schema compatibility with `schema_v1` — OPEN QUESTION, resolved empirically
in Step 5 above, not assumed from the shared version number:**
<Fill in the actual Step 5 output here: events parsed, whether schema_v1
recognized the shape at all, whether a schema_v2 row is needed, whether
`agent` derivation returned None for every event as expected for a
non-LangGraph framework.>

**Known ground truth:** `writing_task` has an explicit `context=[research_task]`
dependency (CrewAI's own handoff mechanism) — this is one real, known handoff
we can check Extraction against in Task 9, independent of whether `agent`
derivation works.

**Rules for this trace (per the controller's explicit instruction):**
- NOT part of Corpus v1. NOT used to tune any Suppression/Extraction threshold.
- Consumed exactly once, in Week 3's final task (canary check), after all
  thresholds are already fixed from the Corpus v1 baseline.
- If Extraction finds nothing on this trace, that is itself the honest
  result to report — not a reason to go back and re-tune against it.
```

- [ ] **Step 7: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add research/week3/canary/pyproject.toml research/week3/canary/crew_app.py \
        research/week3/canary/capture_canary.sh research/week3/canary/README.md \
        research/week3/canary/foreign_trace.json
git commit -m "chore: acquire Week 3 non-NoOB validation canary (CrewAI trace)"
```

---

### Task 2: `Handoff`/`LossReport` models

**Files:**
- Modify: `perpetrator/src/perpetrator/models.py`
- Test: `perpetrator/tests/test_models.py`

**Interfaces:**
- Produces: `Handoff`, `LossReport`, importable as `from perpetrator.models import Handoff, LossReport`. Every later task in this plan imports these exact names.

- [ ] **Step 1: Write the failing test**

Add to `perpetrator/tests/test_models.py`:

```python
def test_loss_report_defaults():
    lr = LossReport(fraction_transferred=0.8)
    assert lr.lost_fields == []
    assert lr.lost_sections == []
    assert lr.truncated_at_capture_involved is False


def test_handoff_round_trip_json():
    h = Handoff(
        from_event_id="span-a",
        to_event_id="span-b",
        carried_content="exports: FooBar",
        mode="structured",
        confidence=0.9,
        loss_report=LossReport(fraction_transferred=0.75, lost_fields=["imports"]),
    )
    dumped = h.model_dump_json()
    restored = Handoff.model_validate_json(dumped)
    assert restored == h
    assert restored.mode == "structured"
```

Add the import at the top of the test file:

```python
from perpetrator.models import Event, EventKind, Handoff, LossReport, Payload, PayloadMessage
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "/c/workspace/Perpetrator/perpetrator"
uv run pytest tests/test_models.py -v
```

Expected: FAIL — `ImportError: cannot import name 'Handoff'`.

- [ ] **Step 3: Add the models**

Append to `perpetrator/src/perpetrator/models.py`:

```python
class LossReport(BaseModel):
    """Completeness estimate for one found Handoff (spec 4.2 point 4).

    truncated_at_capture_involved mirrors Event.tokens_unreliable's pattern:
    never dropped, but downstream consumers (D2 in Week 4) must check it and
    exclude such handoffs from corruption verdicts -- spec 4.2 point 4:
    payloads flagged truncated_at_capture must not participate in the loss
    estimate, since capture-time truncation and handoff-caused loss are
    otherwise indistinguishable.
    """

    fraction_transferred: float
    lost_fields: list[str] = []
    lost_sections: list[str] = []
    truncated_at_capture_involved: bool = False


class Handoff(BaseModel):
    """A found data_flow edge: Extraction's conclusion that a fragment of
    from_event's output is present in to_event's input (spec 3.2)."""

    from_event_id: str
    to_event_id: str
    carried_content: str
    mode: str  # "structured" | "text"
    confidence: float
    loss_report: LossReport
```

- [ ] **Step 4: Run test to verify it passes**

```bash
uv run pytest tests/test_models.py -v
```

Expected: 6 passed (4 existing + 2 new).

- [ ] **Step 5: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add perpetrator/src/perpetrator/models.py perpetrator/tests/test_models.py
git commit -m "feat: add Handoff/LossReport models (spec 3.2, 4.2)"
```

---

### Task 3: Suppression — phase-independent, shingle-based background classifier

**Files:**
- Create: `perpetrator/src/perpetrator/suppression/__init__.py`
- Create: `perpetrator/src/perpetrator/suppression/frequency.py`
- Test: `perpetrator/tests/suppression/__init__.py`
- Test: `perpetrator/tests/suppression/test_frequency.py`
- Create: `research/week3/suppression_acceptance_check.py`

**Interfaces:**
- Consumes: `Event` from `perpetrator.models`.
- Produces: `find_background(events, shingle_size=20, min_event_count=3) -> BackgroundIndex`, `BackgroundIndex.strip_background(text) -> str`, `BackgroundIndex.is_background_block(shingle) -> bool`, importable as `from perpetrator.suppression import find_background, BackgroundIndex`. Task 5/6's structured/text matchers both call `strip_background` before matching. Note the parameter is named `shingle_size`, not `block_size` — this is deliberate (see design note).

**Design note — corrected per controller review, fixed-grid blocking was wrong:** a first draft of this task split each event's text into non-overlapping blocks at absolute offsets (0-50, 50-100, ...). That is **phase-dependent and breaks on real data**: the same shared system-prompt text preceded by a different variable prefix (agent name, iteration counter, a different BRD length before it) lands at a different absolute offset in every event, so the grid never produces the same block string twice and `min_event_count` never accumulates — Suppression silently does nothing. The original unit tests didn't catch this because `_SHARED` was always placed at offset 0 in every test event.

**Fix: sliding-window shingles, not a fixed grid.** For each event, extract *every* substring of length `shingle_size` starting at *every* character position (not just multiples of `shingle_size`) — a shared substring produces the identical shingle values regardless of what precedes it, as long as the shingle window itself doesn't straddle the boundary between prefix and shared content. Count each shingle by the **set of distinct event ids** it appears in (dedupe within one event first, so an event repeating a phrase internally doesn't inflate its own "spread"). `strip_background` marks every character position touched by any background-classified shingle window and removes it — the same "mark covered positions, keep the rest" idea Week 1's research-only `strip_shared_blocks()` (`research/week1/fanout_analysis.py`) used with pairwise `difflib.SequenceMatcher`, but driven by the cheap frequency-based shingle set instead of O(N²) pairwise matching, so it scales to a whole trace.

- [ ] **Step 1: Write the failing tests, including one that proves phase-independence**

`perpetrator/tests/suppression/__init__.py`: empty file.

`perpetrator/tests/suppression/test_frequency.py`:

```python
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background


def _make_event(event_id: str, text: str) -> Event:
    return Event(
        id=event_id,
        trace_id="t1",
        parent_id=None,
        agent="agent",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        inputs=Payload(messages=[PayloadMessage(role="user", content=text)]),
        outputs=Payload(),
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        status="ok",
    )


_SHARED = "SYSTEM PROMPT SHARED VERBATIM ACROSS EVERY CALL IN THIS RUN--PAD-EXTRA"  # len 70+


def test_find_background_flags_shingle_despite_different_variable_prefixes():
    # THE critical case a fixed-grid design fails: same shared text, but each
    # event has a DIFFERENT-length variable prefix in front of it, so `_SHARED`
    # starts at a different absolute offset in every event.
    events = [
        _make_event("e1", "agent-ba: " + _SHARED),        # prefix len 10
        _make_event("e2", "agent-sa-iter2: " + _SHARED),  # prefix len 16
        _make_event("e3", "x: " + _SHARED),                # prefix len 3
    ]
    index = find_background(events, shingle_size=20, min_event_count=3)
    # a 20-char window taken from well inside _SHARED (clear of any prefix
    # boundary effects) must be flagged regardless of the differing prefixes.
    inner_shingle = _SHARED[15:35]
    assert index.is_background_block(inner_shingle)


def test_find_background_does_not_flag_shingle_seen_in_too_few_events():
    events = [
        _make_event("e1", "A" * 20 + " tail-one"),
        _make_event("e2", "B" * 20 + " tail-two"),
    ]
    index = find_background(events, shingle_size=20, min_event_count=3)
    assert not index.is_background_block("A" * 20)


def test_strip_background_removes_shared_text_despite_phase_shift():
    events = [
        _make_event("e1", "ba: " + _SHARED + "UNIQUE-CONTENT-ONE-XYZ"),
        _make_event("e2", "sa-2: " + _SHARED + "UNIQUE-CONTENT-TWO-XYZ"),
        _make_event("e3", "z: " + _SHARED + "UNIQUE-CONTENT-THREE-X"),
    ]
    index = find_background(events, shingle_size=20, min_event_count=3)
    stripped = index.strip_background("ba: " + _SHARED + "UNIQUE-CONTENT-ONE-XYZ")
    assert "UNIQUE-CONTENT-ONE-XYZ" in stripped
    assert _SHARED[15:35] not in stripped
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd "/c/workspace/Perpetrator/perpetrator"
uv run pytest tests/suppression/test_frequency.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.suppression'`.

- [ ] **Step 3: Write `frequency.py`**

`perpetrator/src/perpetrator/suppression/frequency.py`:

```python
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from perpetrator.models import Event


@dataclass
class BackgroundIndex:
    background_shingles: set[str] = field(default_factory=set)
    shingle_size: int = 20

    def is_background_block(self, shingle: str) -> bool:
        return shingle in self.background_shingles

    def strip_background(self, text: str) -> str:
        """Mark every character position touched by any background-classified
        shingle window, then return only the uncovered positions -- the
        remaining 'variable part' of text. Phase-independent: it doesn't
        matter where in `text` a background shingle starts."""
        covered = [False] * len(text)
        for i in range(0, len(text) - self.shingle_size + 1):
            shingle = text[i : i + self.shingle_size]
            if shingle in self.background_shingles:
                for j in range(i, i + self.shingle_size):
                    covered[j] = True
        return "".join(ch for ch, is_covered in zip(text, covered) if not is_covered)


def find_background(events: list[Event], shingle_size: int = 20, min_event_count: int = 3) -> BackgroundIndex:
    """Sliding-window shingles (spec 4.3's IDF-like mechanism), NOT a fixed
    grid -- a fixed grid is phase-dependent and misses shared text preceded
    by a variable-length prefix (see this task's design note). A shingle
    appearing in at least min_event_count DISTINCT events is background."""
    shingle_to_events: dict[str, set[str]] = defaultdict(set)
    for event in events:
        text = event.inputs.flat_text() + event.outputs.flat_text()
        seen_in_this_event: set[str] = set()
        for i in range(0, len(text) - shingle_size + 1):
            seen_in_this_event.add(text[i : i + shingle_size])
        for shingle in seen_in_this_event:
            shingle_to_events[shingle].add(event.id)

    background = {s for s, event_ids in shingle_to_events.items() if len(event_ids) >= min_event_count}
    return BackgroundIndex(background_shingles=background, shingle_size=shingle_size)
```

`perpetrator/src/perpetrator/suppression/__init__.py`:

```python
from perpetrator.suppression.frequency import BackgroundIndex, find_background

__all__ = ["BackgroundIndex", "find_background"]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/suppression/ -v
```

Expected: 3 passed.

- [ ] **Step 5: MANDATORY real-trace acceptance check — unit tests on synthetic data are not sufficient sign-off for Suppression**

Per the controller's explicit review: Suppression is only accepted once it demonstrably classifies NoOB's *real* shared system-prompt content as background on a *real* trace, and does not flag real per-file variable content. Write `research/week3/suppression_acceptance_check.py`:

```python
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
```

Run it and inspect the real output:

```bash
cd "/c/workspace/Perpetrator"
python research/week3/suppression_acceptance_check.py
```

Expected: both assertions pass, with real printed numbers (chunk repr, stripped-length delta, background fraction) — **do not proceed to Task 4 until this script passes on the real trace and the printed numbers have been shown to the controller.** If it does not pass, Suppression is not done — tune `shingle_size`/`min_event_count` and re-run against the real trace, not against synthetic tests, until it does.

- [ ] **Step 6: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add perpetrator/src/perpetrator/suppression/ perpetrator/tests/suppression/ research/week3/suppression_acceptance_check.py
git commit -m "feat: add phase-independent shingle-based Suppression, verified on a real Corpus v1 trace (spec 4.3)"
```

---

### Task 4: Extraction — candidate pruning

**Files:**
- Create: `perpetrator/src/perpetrator/extraction/__init__.py` (placeholder for now, filled in Task 7)
- Create: `perpetrator/src/perpetrator/extraction/pruning.py`
- Test: `perpetrator/tests/extraction/__init__.py`
- Test: `perpetrator/tests/extraction/test_pruning.py`

**Interfaces:**
- Consumes: `Event` from `perpetrator.models`.
- Produces: `prune_candidates(events, depth_window=10) -> list[tuple[Event, Event]]`, importable as `from perpetrator.extraction.pruning import prune_candidates`.

**Design note:** spec §4.2 point 1 — pairs limited to same `trace_id`, temporal validity (`A.t_end <= B.t_start`), and a configurable depth window K (default: K nearest temporal predecessors). This avoids the O(N²) blowup the spec explicitly warns about.

- [ ] **Step 1: Write the failing test**

`perpetrator/tests/extraction/__init__.py`: empty file.

`perpetrator/tests/extraction/test_pruning.py`:

```python
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload
from perpetrator.extraction.pruning import prune_candidates


def _make_event(event_id: str, trace_id: str, start_offset: int) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=start_offset)
    return Event(
        id=event_id,
        trace_id=trace_id,
        parent_id=None,
        agent="agent",
        kind=EventKind.LLM_CALL,
        t_start=start,
        t_end=start + timedelta(seconds=1),
        inputs=Payload(),
        outputs=Payload(),
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        status="ok",
    )


def test_prune_candidates_respects_temporal_validity():
    a = _make_event("a", "t1", 0)
    b = _make_event("b", "t1", 5)
    pairs = prune_candidates([a, b], depth_window=10)
    assert (a, b) in pairs
    assert (b, a) not in pairs  # b ends after a starts -- not valid the other way


def test_prune_candidates_respects_trace_isolation():
    a = _make_event("a", "t1", 0)
    b = _make_event("b", "t2", 5)  # different trace
    pairs = prune_candidates([a, b], depth_window=10)
    assert pairs == []


def test_prune_candidates_respects_depth_window():
    events = [_make_event(f"e{i}", "t1", i) for i in range(5)]
    last = events[-1]
    pairs = prune_candidates(events, depth_window=2)
    predecessors_of_last = [a.id for a, b in pairs if b.id == last.id]
    assert len(predecessors_of_last) == 2
    assert set(predecessors_of_last) == {"e3", "e2"}  # the 2 nearest before e4
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "/c/workspace/Perpetrator/perpetrator"
uv run pytest tests/extraction/test_pruning.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.extraction'`.

- [ ] **Step 3: Write `pruning.py`**

`perpetrator/src/perpetrator/extraction/pruning.py`:

```python
from __future__ import annotations

from collections import defaultdict

from perpetrator.models import Event


def prune_candidates(events: list[Event], depth_window: int = 10) -> list[tuple[Event, Event]]:
    """For each event B, pair it with up to depth_window events A that
    (a) share B's trace_id, (b) ended at or before B started, ordered by
    most-recently-ended first (spec 4.2 point 1)."""
    by_trace: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        by_trace[e.trace_id].append(e)

    pairs: list[tuple[Event, Event]] = []
    for trace_events in by_trace.values():
        trace_events_sorted = sorted(trace_events, key=lambda e: e.t_start)
        for b in trace_events_sorted:
            candidates = [a for a in trace_events_sorted if a.id != b.id and a.t_end <= b.t_start]
            candidates.sort(key=lambda a: a.t_end, reverse=True)
            for a in candidates[:depth_window]:
                pairs.append((a, b))
    return pairs
```

`perpetrator/src/perpetrator/extraction/__init__.py` (placeholder, extended in Task 7):

```python
from perpetrator.extraction.pruning import prune_candidates

__all__ = ["prune_candidates"]
```

- [ ] **Step 4: Run test to verify it passes**

```bash
uv run pytest tests/extraction/test_pruning.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add perpetrator/src/perpetrator/extraction/ perpetrator/tests/extraction/
git commit -m "feat: add Extraction candidate pruning (spec 4.2 point 1)"
```

---

### Task 5: Extraction — structured-mode matching

**Files:**
- Create: `perpetrator/src/perpetrator/extraction/structured.py`
- Test: `perpetrator/tests/extraction/test_structured.py`

**Interfaces:**
- Consumes: `Event`, `Handoff`, `LossReport` from `perpetrator.models`; `BackgroundIndex` from `perpetrator.suppression`.
- Produces: `match_structured(a, b, background) -> Handoff | None`, importable as `from perpetrator.extraction.structured import match_structured`. Task 7's orchestrator calls this first, before falling back to text-mode.

**Design note:** per spec §4.2 point 3 and Week 1's validated finding (`research/week1/findings.md` — 37/37 exact field matches for NoOB's architect→file_generator fan-out): if A's output contains a JSON message, match by **decoded field values**, not raw text diff. `_flatten_json_values` walks the decoded structure recursively and collects every string leaf (length ≥ 3, to skip single-character noise).

**Correction — a length threshold alone is not enough to avoid false positives.** Checked empirically against the real `week2-run-1-todo.json` architect output (`research/week2/corpus/`): its `file_manifest` has 5 entries, and the literal string `"none"` (4 chars) appears **6 times** across just those 5 entries (`imports`/`exports` default to `"none"` whenever a file has no dependencies) — while a genuinely distinctive value like the file path `"app.js"` is only 6 characters. A length cutoff cannot cleanly separate the two (some real file names are that short too, e.g. `.env`, `a.py`), so a naive substring match on `"none"` would produce false-positive handoffs against *any* downstream prompt that happens to contain the word "none" for unrelated reasons.

**Fix: the same IDF-style idea Suppression already applies to text blocks, applied here to structured field values.** `_significant_values` counts occurrences of each flattened value **within A's own decoded output** and keeps only values that occur exactly once — i.e. values that are actually distinctive *for this specific output*, not generic filler repeated across every list entry (`"none"`, `"true"`, `"pending"`, etc.). Only significant values are used for matching, and `fraction_transferred`/`lost_fields` are computed over the significant-value universe only, since a missing `"none"` isn't real information loss.

- [ ] **Step 0: Confirm the empirical finding before writing the fix (optional but recommended — grounds the fix in real data, not assumption)**

```bash
cd "/c/workspace/Perpetrator"
python -c "
import json
with open('research/week2/corpus/week2-run-1-todo.json', encoding='utf-8') as f:
    for line in f:
        line = line.strip()
        if not line: continue
        payload = json.loads(line)
        for rs in payload.get('resourceSpans', []):
            for ss in rs.get('scopeSpans', []):
                for span in ss.get('spans', []):
                    attrs = {a['key']: a for a in span.get('attributes', [])}
                    if 'gen_ai.output.messages' not in attrs: continue
                    raw = attrs['gen_ai.output.messages']['value'].get('stringValue', '')
                    if 'file_manifest' not in raw: continue
                    msgs = json.loads(raw)
                    text = ''.join(p.get('content','') for m in msgs for p in m.get('parts',[]) if p.get('type')=='text')
                    decoded = json.loads(text)
                    for entry in decoded.get('file_manifest', []):
                        print(entry)
"
```

Expected: prints 5 real file entries; `\"none\"` recurs across several `imports`/`exports` fields while `path`/`description` values are each unique — confirming the fix's premise directly.

- [ ] **Step 1: Write the failing test**

`perpetrator/tests/extraction/test_structured.py`:

```python
import json
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background
from perpetrator.extraction.structured import match_structured


def _event_with_output(event_id: str, output_text: str, is_json: bool) -> Event:
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent="architect",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(messages=[PayloadMessage(role="assistant", content=output_text, is_json=is_json)]),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def _event_with_input(event_id: str, input_text: str) -> Event:
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent="file_generator",
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, 0, 0, 2, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 3, tzinfo=timezone.utc),
        inputs=Payload(messages=[PayloadMessage(role="user", content=input_text)]), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_match_structured_finds_carried_field_and_reports_lost_field():
    architect_output = json.dumps({
        "file_manifest": [
            {"path": "app.js", "description": "Main entrypoint", "exports": "startApp", "imports": "none"},
            {"path": "utils.js", "description": "Helper functions", "exports": "formatDate", "imports": "none"},
        ]
    })
    a = _event_with_output("architect-1", architect_output, is_json=True)
    b = _event_with_input("gen-app-js", "File to generate: app.js\nExports: startApp\nImports: none")

    background = find_background([a, b], shingle_size=20, min_event_count=999)  # nothing flagged as background
    handoff = match_structured(a, b, background)

    assert handoff is not None
    assert handoff.mode == "structured"
    assert handoff.from_event_id == "architect-1"
    assert handoff.to_event_id == "gen-app-js"
    assert "startApp" in handoff.carried_content
    assert "Main entrypoint" in handoff.loss_report.lost_fields  # not present in gen-app-js's prompt


def test_match_structured_returns_none_when_output_is_not_json():
    a = _event_with_output("a1", "just plain text, not json", is_json=False)
    b = _event_with_input("b1", "some prompt text")
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    assert match_structured(a, b, background) is None


def test_match_structured_flags_truncated_at_capture_involvement():
    architect_output = json.dumps({"file_manifest": [{"path": "app.js", "exports": "startApp"}]})
    a = _event_with_output("architect-1", architect_output, is_json=True)
    a.outputs.truncated_at_capture = True  # simulates an SDK-level capture truncation
    b = _event_with_input("gen-app-js", "File to generate: app.js\nExports: startApp")

    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_structured(a, b, background)

    assert handoff is not None
    assert handoff.loss_report.truncated_at_capture_involved is True


def test_match_structured_ignores_non_distinctive_repeated_values():
    # "none" recurs for both files' imports/exports -- empirically the most
    # common NoOB field value (found 6x across 5 real file_manifest entries
    # in week2-run-1-todo.json). It must never drive a match by itself, even
    # when it happens to literally appear in B's prompt for unrelated reasons.
    architect_output = json.dumps({
        "file_manifest": [
            {"path": "a.js", "description": "First unique file description", "exports": "none", "imports": "none"},
            {"path": "b.js", "description": "Second unique file description", "exports": "none", "imports": "none"},
        ]
    })
    a = _event_with_output("architect-1", architect_output, is_json=True)
    # gen-c-js shares NOTHING distinctive with either file entry -- it just
    # happens to contain the word "none", which must not trigger a match.
    b = _event_with_input("gen-c-js", "File to generate: c.js\nDependencies: none")
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    assert match_structured(a, b, background) is None
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "/c/workspace/Perpetrator/perpetrator"
uv run pytest tests/extraction/test_structured.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.extraction.structured'`.

- [ ] **Step 3: Write `structured.py`**

`perpetrator/src/perpetrator/extraction/structured.py`:

```python
from __future__ import annotations

import json
from collections import Counter

from perpetrator.models import Event, Handoff, LossReport
from perpetrator.suppression import BackgroundIndex

_MIN_VALUE_LEN = 3


def _flatten_json_values(obj: object) -> list[str]:
    """Recursively collect every string leaf value in a decoded JSON structure."""
    values: list[str] = []
    if isinstance(obj, dict):
        for v in obj.values():
            values.extend(_flatten_json_values(v))
    elif isinstance(obj, list):
        for item in obj:
            values.extend(_flatten_json_values(item))
    elif isinstance(obj, str) and len(obj) >= _MIN_VALUE_LEN:
        values.append(obj)
    return values


def _significant_values(field_values: list[str]) -> list[str]:
    """IDF-style filter (same idea as Suppression's shingle frequency, applied
    to structured field values): a value repeated across multiple entries
    within THIS SAME decoded output is generic filler, not distinctive --
    empirically the shortest, most common such value in real NoOB output is
    "none" (6 occurrences across 5 real file_manifest entries in
    week2-run-1-todo.json), which is shorter than some genuinely distinctive
    values (e.g. the 6-char path "app.js") -- so a length threshold alone
    cannot separate them. Only globally-unique-within-this-output values are
    used as match candidates."""
    counts = Counter(field_values)
    return [v for v in field_values if counts[v] == 1]


def match_structured(a: Event, b: Event, background: BackgroundIndex) -> Handoff | None:
    """If A's output contains a JSON message, check whether its decoded,
    significant (non-repeated-within-this-output) field values are present
    as exact substrings in B's input (after background subtraction). Returns
    a Handoff (mode='structured') if at least one significant field matched,
    else None (spec 4.2 point 3, Week 1's 37/37-field finding)."""
    json_message = next((m for m in a.outputs.messages if m.is_json), None)
    if json_message is None:
        return None
    try:
        decoded = json.loads(json_message.content)
    except json.JSONDecodeError:
        return None

    field_values = _flatten_json_values(decoded)
    significant = _significant_values(field_values)
    if not significant:
        return None

    b_variable = background.strip_background(b.inputs.flat_text())
    matched = [v for v in significant if v in b_variable]
    if not matched:
        return None

    lost_fields = [v for v in significant if v not in matched]
    fraction = len(matched) / len(significant)
    confidence = min(0.95, 0.5 + 0.45 * fraction)
    truncated_involved = a.outputs.truncated_at_capture or b.inputs.truncated_at_capture

    return Handoff(
        from_event_id=a.id,
        to_event_id=b.id,
        carried_content="; ".join(matched)[:2000],
        mode="structured",
        confidence=confidence,
        loss_report=LossReport(
            fraction_transferred=fraction,
            lost_fields=lost_fields[:20],
            truncated_at_capture_involved=truncated_involved,
        ),
    )
```

- [ ] **Step 4: Run test to verify it passes**

```bash
uv run pytest tests/extraction/test_structured.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add perpetrator/src/perpetrator/extraction/structured.py perpetrator/tests/extraction/test_structured.py
git commit -m "feat: add Extraction structured-mode (JSON field) matching (spec 4.2 point 3)"
```

---

### Task 6: Extraction — text-mode matching (exact substring + MinHash)

**Files:**
- Create: `perpetrator/src/perpetrator/extraction/text.py`
- Modify: `perpetrator/pyproject.toml` (add `datasketch`)
- Test: `perpetrator/tests/extraction/test_text.py`

**Interfaces:**
- Consumes: `Event`, `Handoff`, `LossReport` from `perpetrator.models`; `BackgroundIndex` from `perpetrator.suppression`.
- Produces: `match_text(a, b, background, min_block_size=20, similarity_threshold=0.5) -> Handoff | None`, importable as `from perpetrator.extraction.text import match_text`. Task 7's orchestrator falls back to this when `match_structured` returns `None`.

**Design note:** per spec §4.2 point 3 — exact substring first (cheap, catches verbatim carries), then MinHash n-gram similarity for near-duplicate (partially-paraphrased) blocks, with the minimum block size as a documented, sensitivity-tested parameter (Week 1: fan-out pass rate went 10.5%→47.4% as the text-diff threshold dropped 50→20 chars). MinHash seed is fixed (spec §5.2 reproducibility).

- [ ] **Step 1: Add `datasketch` dependency**

Edit `perpetrator/pyproject.toml`:

```toml
dependencies = [
    "pydantic>=2.0",
    "orjson>=3.10",
    "datasketch>=1.6",
]
```

```bash
cd "/c/workspace/Perpetrator/perpetrator"
python -m uv sync --extra dev
```

Expected: `datasketch` installs cleanly (pure Python, no native build step).

- [ ] **Step 2: Write the failing test**

`perpetrator/tests/extraction/test_text.py`:

```python
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.suppression import find_background
from perpetrator.extraction.text import match_text


def _event(event_id: str, agent: str, text: str, is_output: bool) -> Event:
    payload = Payload(messages=[PayloadMessage(role="assistant" if is_output else "user", content=text)])
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent,
        kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        t_end=datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        inputs=Payload() if is_output else payload,
        outputs=payload if is_output else Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_match_text_finds_exact_substring_carry():
    shared_text = "The QA report says three tests failed on line 42 of app.py"
    a = _event("qa-1", "qa", shared_text, is_output=True)
    b = _event("fixer-1", "code_fixer", f"Please fix this: {shared_text}", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)
    assert handoff is not None
    assert handoff.mode == "text"
    assert handoff.loss_report.fraction_transferred == 1.0


def test_match_text_returns_none_for_unrelated_content():
    a = _event("a1", "qa", "completely unrelated output text about test failures", is_output=True)
    b = _event("b1", "code_fixer", "a totally different prompt about something else entirely", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)
    assert handoff is None


def test_match_text_flags_truncated_at_capture_involvement():
    shared_text = "The QA report says three tests failed on line 42 of app.py"
    a = _event("qa-1", "qa", shared_text, is_output=True)
    a.outputs.truncated_at_capture = True
    b = _event("fixer-1", "code_fixer", f"Please fix this: {shared_text}", is_output=False)
    background = find_background([a, b], shingle_size=20, min_event_count=999)
    handoff = match_text(a, b, background, min_block_size=20)
    assert handoff is not None
    assert handoff.loss_report.truncated_at_capture_involved is True
```

- [ ] **Step 3: Run test to verify it fails**

```bash
cd "/c/workspace/Perpetrator/perpetrator"
uv run pytest tests/extraction/test_text.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.extraction.text'`.

- [ ] **Step 4: Write `text.py`**

`perpetrator/src/perpetrator/extraction/text.py`:

```python
from __future__ import annotations

from datasketch import MinHash

from perpetrator.models import Event, Handoff, LossReport
from perpetrator.suppression import BackgroundIndex

MINHASH_SEED = 42
_NUM_PERM = 128


def _ngram_blocks(text: str, block_size: int) -> list[str]:
    return [text[i : i + block_size] for i in range(0, len(text), block_size) if len(text[i : i + block_size]) >= block_size]


def _minhash(block: str) -> MinHash:
    m = MinHash(num_perm=_NUM_PERM, seed=MINHASH_SEED)
    for i in range(len(block) - 2):
        m.update(block[i : i + 3].encode("utf-8"))
    return m


def _best_similarity(block: str, candidates: list[str]) -> float:
    if not candidates:
        return 0.0
    block_mh = _minhash(block)
    best = 0.0
    for cand in candidates:
        sim = block_mh.jaccard(_minhash(cand))
        best = max(best, sim)
    return best


def match_text(
    a: Event,
    b: Event,
    background: BackgroundIndex,
    min_block_size: int = 20,
    similarity_threshold: float = 0.5,
) -> Handoff | None:
    """Exact-substring fast path, then MinHash n-gram near-duplicate matching
    on fixed-size blocks of A's (background-stripped) output against B's
    (background-stripped) input (spec 4.2 point 3)."""
    a_text = background.strip_background(a.outputs.flat_text())
    b_variable = background.strip_background(b.inputs.flat_text())
    truncated_involved = a.outputs.truncated_at_capture or b.inputs.truncated_at_capture

    if len(a_text) < min_block_size or not b_variable:
        return None

    if a_text in b_variable:
        return Handoff(
            from_event_id=a.id,
            to_event_id=b.id,
            carried_content=a_text[:2000],
            mode="text",
            confidence=0.9,
            loss_report=LossReport(fraction_transferred=1.0, truncated_at_capture_involved=truncated_involved),
        )

    a_blocks = _ngram_blocks(a_text, min_block_size)
    b_blocks = _ngram_blocks(b_variable, min_block_size)
    if not a_blocks:
        return None

    matched_blocks = [blk for blk in a_blocks if _best_similarity(blk, b_blocks) >= similarity_threshold]
    if not matched_blocks:
        return None

    fraction = len(matched_blocks) / len(a_blocks)
    confidence = min(0.85, 0.3 + 0.55 * fraction)

    return Handoff(
        from_event_id=a.id,
        to_event_id=b.id,
        carried_content=" ".join(matched_blocks)[:2000],
        mode="text",
        confidence=confidence,
        loss_report=LossReport(fraction_transferred=fraction, truncated_at_capture_involved=truncated_involved),
    )
```

- [ ] **Step 5: Run test to verify it passes**

```bash
uv run pytest tests/extraction/test_text.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add perpetrator/pyproject.toml perpetrator/uv.lock perpetrator/src/perpetrator/extraction/text.py perpetrator/tests/extraction/test_text.py
git commit -m "feat: add Extraction text-mode (exact substring + MinHash) matching (spec 4.2 point 3, 5.2)"
```

---

### Task 7: `extract_handoffs()` orchestrator

**Files:**
- Modify: `perpetrator/src/perpetrator/extraction/__init__.py`
- Test: `perpetrator/tests/extraction/test_orchestrator.py`

**Interfaces:**
- Consumes: `prune_candidates` (Task 4), `match_structured` (Task 5), `match_text` (Task 6), `find_background` (Task 3).
- Produces: `extract_handoffs(events, depth_window=10, shingle_size=20, min_event_count=3, text_min_block_size=20, text_similarity_threshold=0.5) -> list[Handoff]`, importable as `from perpetrator.extraction import extract_handoffs`. Task 8's baseline measurement and Task 9's canary check both call this exact function.

- [ ] **Step 1: Write the failing test**

`perpetrator/tests/extraction/test_orchestrator.py`:

```python
import json
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.extraction import extract_handoffs


def _event(event_id: str, agent: str, offset: int, input_text: str = "", output_text: str = "", output_is_json: bool = False) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=[PayloadMessage(role="user", content=input_text)] if input_text else []),
        outputs=Payload(messages=[PayloadMessage(role="assistant", content=output_text, is_json=output_is_json)] if output_text else []),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_extract_handoffs_finds_structured_edge_and_ignores_shared_boilerplate():
    boilerplate = "COMMON SYSTEM PROMPT REPEATED IN EVERY CALL OF THIS RUN----X"  # >= 50 chars
    architect_output = json.dumps({"file_manifest": [{"path": "app.js", "exports": "startApp"}]})

    architect = _event("architect", "architect", 0, input_text=boilerplate + "brd", output_text=architect_output, output_is_json=True)
    gen_app = _event("gen-app", "file_generator", 5, input_text=boilerplate + "File to generate: app.js exports startApp")
    # a third, unrelated event carrying the SAME boilerplate so Suppression has >=3 events to flag it
    unrelated = _event("unrelated", "qa", 10, input_text=boilerplate + "totally different content")

    handoffs = extract_handoffs([architect, gen_app, unrelated], min_event_count=3)

    structured = [h for h in handoffs if h.mode == "structured" and h.from_event_id == "architect" and h.to_event_id == "gen-app"]
    assert len(structured) == 1
    assert "startApp" in structured[0].carried_content
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd "/c/workspace/Perpetrator/perpetrator"
uv run pytest tests/extraction/test_orchestrator.py -v
```

Expected: FAIL — `ImportError: cannot import name 'extract_handoffs'`.

- [ ] **Step 3: Write the orchestrator**

Replace `perpetrator/src/perpetrator/extraction/__init__.py`:

```python
from __future__ import annotations

from perpetrator.models import Event, Handoff
from perpetrator.suppression import find_background
from perpetrator.extraction.pruning import prune_candidates
from perpetrator.extraction.structured import match_structured
from perpetrator.extraction.text import match_text

__all__ = ["extract_handoffs", "prune_candidates"]


def extract_handoffs(
    events: list[Event],
    depth_window: int = 10,
    shingle_size: int = 20,
    min_event_count: int = 3,
    text_min_block_size: int = 20,
    text_similarity_threshold: float = 0.5,
) -> list[Handoff]:
    """Public Extraction entrypoint (spec 4.2): background subtraction, then
    candidate pruning, then structured-mode matching with a text-mode
    fallback for each pruned pair."""
    background = find_background(events, shingle_size=shingle_size, min_event_count=min_event_count)
    pairs = prune_candidates(events, depth_window=depth_window)

    handoffs: list[Handoff] = []
    for a, b in pairs:
        handoff = match_structured(a, b, background)
        if handoff is None:
            handoff = match_text(a, b, background, min_block_size=text_min_block_size, similarity_threshold=text_similarity_threshold)
        if handoff is not None:
            handoffs.append(handoff)
    return handoffs
```

- [ ] **Step 4: Run test to verify it passes**

```bash
uv run pytest tests/extraction/ -v
```

Expected: all extraction tests pass (structured, text, pruning, orchestrator).

- [ ] **Step 5: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add perpetrator/src/perpetrator/extraction/__init__.py perpetrator/tests/extraction/test_orchestrator.py
git commit -m "feat: add extract_handoffs() orchestrator tying Suppression+Extraction together"
```

---

### Task 8: Ground-truth handoff sample + precision/recall baseline on Corpus v1

**Files:**
- Create: `research/week3/ground_truth_handoffs.json`
- Create: `research/week3/measure_baseline.py`
- Create: `research/week3/extraction-baseline.md`

**Interfaces:**
- Consumes: `parse_trace_file` (Ingest, Week 2), `extract_handoffs` (Task 7), Corpus v1 trace files (`research/week2/corpus/*.json`).
- Produces: the spec §7 Week 3 DoD line — "На корпусе: handoffs находятся, precision/recall извлечения измерены и зафиксированы как бейзлайн."

**Why manual annotation, not exhaustive ground truth:** exhaustively confirming every candidate pair across all 14 corpus traces by hand is infeasible and unnecessary. Following the same rigor as Week 1's `compare_handoff.py` methodology, this task manually verifies a representative, evidence-checked sample of pairs — both positive (real handoffs) and negative (plausible-looking but unrelated pairs) — from 3 corpus traces chosen for handoff-type diversity:
- `research/week2/corpus/week2-run-1-todo.json` — clean run: `ba`→`sa`, `sa`→`architect`, `architect`→`file_generator` fan-out (the pattern Week 1 already validated field-by-field, 37/37).
- `research/week2/corpus/week2-fix-4-wordcount-inject.json` — the positive-fix trace: `qa`→`code_fixer`, `code_fixer`→`file_generator` (fix-mode), previously unverified handoff types.
- `research/week2/corpus/week2-run-9-recipe.json` — a second clean run, for negative-pair sampling (sibling `file_generator` calls that should NOT match each other).

- [ ] **Step 1: Manually inspect and record ground-truth pairs**

Use the same inspection approach as `research/week1/compare_handoff.py` (JSON-decode outputs first, compare against the specific downstream prompt directly) to identify, for each of the 3 traces above:
- At least 3 real positive pairs per trace (confirmed by direct inspection that content genuinely carries over), spanning different agent-pair types where present.
- At least 2 real negative pairs per trace (plausible candidates — e.g. two sibling `file_generator` calls, or `ba`→ a `file_generator` call that has nothing to do with `ba`'s output — confirmed by inspection that no real content transfer occurred).

Record findings in `research/week3/ground_truth_handoffs.json`:

```json
{
  "pairs": [
    {
      "trace_file": "week2-run-1-todo.json",
      "from_event_agent": "sa",
      "to_event_agent": "architect",
      "is_real_handoff": true,
      "note": "sa's tech_spec is f-string-embedded verbatim into architect's prompt (graph_utils/architect.py)"
    }
  ]
}
```

(The implementer fills this in from direct trace inspection — this is manual research work, not code to write blind. Each entry must cite the specific NoOB source file/line that explains *why* it is or isn't a real handoff, matching Week 1's evidence discipline.)

Target: 15-25 total annotated pairs across the 3 traces, roughly balanced between positive and negative.

**Explicit scope warning (controller review):** 15-25 pairs is a small sample — a single mislabeled or ambiguous pair moves precision/recall by roughly 4-7 percentage points at this N. This is genuinely a small-sample indicative measurement, not a statistically tight benchmark. Say so plainly in `extraction-baseline.md` (Step 4) rather than presenting a single decimal-precision number as if it were solid — this baseline is an input to Week 4's design decisions, not a marketing figure.

- [ ] **Step 2: Write `measure_baseline.py`**

`research/week3/measure_baseline.py`:

```python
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
```

- [ ] **Step 3: Run it and record the real numbers**

```bash
cd "/c/workspace/Perpetrator"
python research/week3/measure_baseline.py
```

Expected: prints real `TP`/`FP`/`FN` and precision/recall — record the actual printed numbers (not invented ones) in Step 4's doc.

- [ ] **Step 4: Write `extraction-baseline.md`**

`research/week3/extraction-baseline.md` — must include: the ground-truth methodology (manual inspection, same rigor as Week 1), the 3 traces used, total annotated pairs, the **actual measured** precision/recall from Step 3's output, and an explicit scope disclaimer that this measures only the annotated sample, not every pair in Corpus v1. **State the numbers as indicative with wide margins, not as a tight benchmark** — at N=15-25 pairs, one mislabeled/ambiguous pair swings precision or recall by roughly 4-7 points; report this explicitly (e.g. "precision 0.82 (indicative, N=19, +/-1 pair = +/-5pts) — a Week 4+ input, not a marketing figure"). If precision or recall is low, do not adjust thresholds to game this specific sample — report honestly.

- [ ] **Step 5: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add research/week3/ground_truth_handoffs.json research/week3/measure_baseline.py research/week3/extraction-baseline.md
git commit -m "docs: measure Extraction precision/recall baseline on Corpus v1 sample (spec 7 Week 3 DoD)"
```

---

### Task 9: Canary check — does Extraction generalize beyond NoOB at all?

**Files:**
- Create: `research/week3/canary/canary-check-result.md`

**Interfaces:**
- Consumes: `parse_trace_file` (Ingest), `extract_handoffs` (Task 7, using the exact defaults/config established by Task 8 — no new tuning here), `research/week3/canary/foreign_trace.json` (Task 1).

**This is the single end-of-week check the controller asked for — not a calibration exercise.** Whatever the result, it is reported as-is.

- [ ] **Step 1: Parse the canary trace**

```bash
cd "/c/workspace/Perpetrator"
python -c "
from pathlib import Path
from perpetrator.ingest import parse_trace_file

result = parse_trace_file(Path('research/week3/canary/foreign_trace.json'))
print('events:', len(result.events))
print('skipped:', result.skipped)
print('agents seen:', sorted({e.agent for e in result.events if e.agent}))
"
```

Expected: `events: N` with `N > 0` (confirms Ingest generalizes — same openllmetry schema row).

- [ ] **Step 2: Run Extraction with Task 8's established config (no new tuning)**

```bash
cd "/c/workspace/Perpetrator"
python -c "
from pathlib import Path
from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs

result = parse_trace_file(Path('research/week3/canary/foreign_trace.json'))
handoffs = extract_handoffs(result.events)
print('handoffs found:', len(handoffs))
for h in handoffs:
    print(f'  {h.from_event_id} -> {h.to_event_id} mode={h.mode} confidence={h.confidence:.2f}')
"
```

Expected: whatever it actually prints — record it verbatim, do not adjust `extract_handoffs`' defaults based on this output.

- [ ] **Step 3: Check whether the ONE known real handoff (research_task -> writing_task, via CrewAI's explicit `context=`) was found**

Cross-reference Step 2's output against which two events correspond to the `Researcher` and `Writer` agents (from Step 1's `agents seen` list) — was a handoff from the researcher's event to the writer's event among the results?

- [ ] **Step 4: Write `canary-check-result.md`**

`research/week3/canary/canary-check-result.md` — record: events parsed, handoffs found (if any), whether the one known real CrewAI handoff was detected, and an honest one-paragraph verdict. Both outcomes are valid, reportable results:
- If found: "confidence in generalization beyond NoOB rises — worth a fuller cross-framework corpus in a later week."
- If not found: "Extraction as built is currently NoOB/LangGraph-specific in some way we haven't isolated yet — found in Week 3, cheaply, rather than Week 5+."

- [ ] **Step 5: Commit**

```bash
cd "/c/workspace/Perpetrator"
git add research/week3/canary/canary-check-result.md
git commit -m "docs: Week 3 canary check -- does Extraction generalize beyond NoOB (spec 7)"
```

---
