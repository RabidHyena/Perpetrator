# Week 5 — Concept Consolidation + D3 Cost Gate + `--deep` Semantic Layer

> **⚠ STATUS ADDENDUM — 2026-07-17 (post-measurement; read this first).** This plan predates the week-5 measurement arc and is NOT executed as written. Authoritative truth is `PERPETRATOR_SPEC.md` §1.5–§1.8, §6 and `research/week5/langgraph-command-probe-findings.md`. Honest current status:
>
> - **Task 1 (TransferMechanics consolidation)** — untouched by findings, **READY**. A real refactor: nest `control_transfer`+`dispatch_index` in a value object, golden snapshot before/after, 110 tests green. **Do FIRST.**
> - **Task 2 (D3 cost gate)** — **CLOSED by measurement** (`cost_usd` 0/323 events; token proxy unreliable on 83%). Not a build: document as `research/week5/cost-data-gate.md` + a §4.5 note.
> - **Task 3 (`--deep` judge)** — **NOT built. Zero code.** `perpetrator.deep` does not exist; no `LossReport.lost_spans`; no `JudgeClient`; no judge verdict has ever been produced or fixtured. Task 3.4's original gate (judge on the NoOB `wordcount-inject` trace) is **obsolete** — that trace's failure is Docker-404, not corruption (§6). What the arc DID produce is the first valid **substrate**: a chain-LangGraph trace with addressed `Command(goto=,update=)` transfer (§1.8), a §1.5 reference at the checker, and a causally-clean injection differential (control PASS / injection FAIL on exactly the cut fact — `research/week5/langgraph_differential.py`). But the engine cannot read it yet (`schema_v1` → 0 events) and reconstruction is masked (`fraction=1.000`). The real Task 3 is a full build: **new ingest row (read langgraph-`Command` spans) → D2 on the addressed payload (unmask) + checker-outcome signal → `lost_spans` → judge core (offline, fake-client tested, §4.8 socket-intercept) → LLM checker whose failure does NOT name the cut fact → live judge gate (key required; verdict + reasoning read by eye THEN, with the weak-model asymmetry rule).**
> - **Order:** Task 1 (isolated refactor) → Task 2 (document) → Task 3 (full build, ending in a live run).
>
> Everything below is the original plan text, preserved as the record of thinking at the time. Where it says "build the judge" as if scoped, see the addendum: the substrate is proven, the judge is unbuilt, and no result is fixtured until it actually runs.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deepen the engine along three axes: (1) collapse four weeks of accumulated patches into one first-class concept — *transfer mechanics* — in both spec and code; (2) run a hard data gate on D3 (cost anomaly) and either build it or record an honest boundary; (3) build the `--deep` LLM-judge layer that D2 was redefined to require (§4.5), behind a flag, with the default path staying offline.

**Architecture:** `Event` gains one nested value object, `TransferMechanics` (`control_transfer` + `dispatch_index`), replacing two flat fields patched in separately during Week 4; `perpetrator.adapters` collapses `apply_control_transfer_policy` + `apply_dispatch_index_policy` into one `apply_transfer_policy`, since both recover the same concept from the same family of Pregel-engine attributes. `outcome` stays a separate axis (it answers "what happened", not "how did control arrive") with its own untouched `apply_outcome_policy`. A new `perpetrator.deep` package holds the LLM judge: a narrow `JudgeClient` Protocol, a pure offline prompt builder, a payload-hash verdict cache, and a ranking-first verdict model. Nothing in `perpetrator.deep` is reachable from the default analysis path.

**Tech Stack:** Python ≥3.11, pydantic v2, networkx, xxhash, pytest. New optional extra `deep` → `openai>=1.0` (used only as an HTTP client against NVIDIA NIM's OpenAI-compatible endpoint; never imported by the default path).

## Global Constraints

- **Publishability is OUT OF SCOPE this week.** Reporter, `--redact`, README, packaging, corpus expansion, historical storage: do not touch. (Spec §7's Week-5 row lists Reporter/redaction/corpus-30+; this plan deliberately departs from it per the controller's framing.)
- **`.env` is read-only and invisible.** Never read, print, edit, or cat it. Secrets are consumed via `os.environ` only; never echo a key value into any output, log, or committed file.
- **`perp analyze` without `--deep` = zero network calls** (§4.8, a claimed and testable property).
- **Token economy (§3.3):** deterministic checks always precede judges; only candidates on the path to the failure are judged; verdicts are cached by hash of the payload material.
- **Never "cause", always "hypothesis + confidence + evidence"** (§3.4, §10).
- Baseline to preserve: **110 passed, 1 skipped** (`.venv/Scripts/python.exe -m pytest -q`, ~43 s).
- All measurement scripts and findings go under `research/week5/`. Plans/specs are the only docs touched; no README work.

---

## Pre-flight measurements (already run — the plan is built on these, not on assumptions)

These were measured against Corpus v1 before writing this plan. They are the reason two of the three tasks look the way they do.

**1. Detector output is stable, so an equivalence gate is well-defined.** Across `PYTHONHASHSEED=0,1,2`, the full 14-trace run produces an identical 66-hypothesis decision surface (`sha256` over `(trace, failure_type, confidence, chain)` = `97aad61c8a423f44fd9bfc32fb3d6fda38b617b542e3b27bb10d1ebc430b96f2`). Task 1's gate extends this to the *full* serialized hypothesis (evidence included).

**2. D3's gate is effectively pre-answered — against D3.**

| Question | Measurement (all 14 traces, 323 events) |
|---|---|
| Does `cost_usd` exist? | **0 / 323 events.** Not garbage — absent. All 60 distinct attribute keys in the corpus were enumerated; not one is cost/price/usd-related. `schema_v1.py:155` hardcodes `cost_usd=None`, citing §2. |
| Is there a usable cost proxy (tokens)? | **No.** `gen_ai.request.max_tokens = 16384` on all 323 spans, while `tokens_out` has **median 163 060** and **max 13 457 816** — physically impossible. 248/300 events already carry `tokens_unreliable=True`. |

This is §2's NVIDIA-telemetry finding in numbers. Sub-question (b) of the gate ("does `cost_usd` give a non-degenerate distribution per pair type?") **has nothing to compute on**. Task 2 is therefore scoped as a rigorous measurement + honest boundary document, not a detector build — with an explicit escape hatch if the measurement contradicts the above.

**3. The `--deep` gate matches the controller's framing exactly.** On the killer demo (`week2-fix-4-wordcount-inject.json`), after the real `merge_hypotheses`: **1 loop finding + 7 corruption candidates**. The genuine injection `sa→architect` sits at confidence **0.455 — 6th of 7** by confidence, below three broadcast-noise candidates (0.725 `architect→file_generator`, 0.613 and 0.590). This is the confidence-blindness §4.5 documented, and exactly the choice the judge must make on semantics.

**4. A blocking prerequisite the framing did not anticipate: the engine does not record WHAT was lost, only HOW MUCH.** The killer-demo `sa→architect` handoff is `mode="text"`, `fraction_transferred=0.283`, and — decisively — **`lost_fields=[]`, `lost_sections=[]`**. `match_text` (`extraction/text.py:53`) computes `matched_blocks` and throws the unmatched ones away. §4.2 point 4 promises "потерянные структурные блоки (JSON-ключи, markdown-секции)"; only the fraction was ever implemented, and `lost_sections` is dead in every code path.

**A judge asked to compare "the semantics of what was lost" against "what downstream failed on" would today receive nothing to reason about.** Task 3.1 closes this gap first, as a pure addition. This is a real spec-vs-code gap found by measurement, not scope creep.

---

## Design decisions taken before Task 1 (with rationale)

**D-1. `TransferMechanics` is a nested value object on `Event`; `outcome` stays separate.** Per the controller: `transfer` = "how it arrived", `outcome` = "what happened" — different axes, and merging them would be a category error, not a consolidation.

**D-2. Two `apply_*` collapse into one, not three into one.** The question posed to the controller sketched a single `apply_framework_policy(events, LangGraphPolicy())` bundling outcome + transfer. **That sketch was wrong and is corrected here.** Bundling them into one policy object would force NoOB's *application-level* outcome knowledge and LangGraph's *engine-level* transfer knowledge into a single class — collapsing precisely the boundary §3.1 fought for ("`perpetrator.adapters.langgraph`, not `.noob`: различие `branch:to:X` vs `__pregel_push` эмитит движок Pregel, а не конкретное приложение — покрывает любой LangGraph-проект бесплатно"). A LangGraph user who is not NoOB must be able to take the transfer policy and none of the outcome policy.

What genuinely collapses is `control_transfer` + `dispatch_index`: one concept, one type, recovered by **one** policy from **one** family of Pregel attributes (`langgraph_triggers`, `langgraph_path`). So: 3 `apply_*` → 2, and the two that merge are the two that were always one idea. Call sites go 3 lines → 2. `Event.transfer` is the thing that now exists.

**D-3. The equivalence gate is a golden snapshot, not just green tests.** Tests prove the cases someone thought to write; the snapshot proves the full decision surface over all 14 real traces is byte-identical. Both are required. Per the controller: **call-site edits in tests must be purely mechanical (field access paths only). If any behavioral assert — "what the detector finds" — has to change to pass, that is not a refactor: STOP and escalate.**

**D-4. The judge's primitive is a RANKING; a "verdict" is the flagged special case.** The controller asked this be answered by the data, not decided upfront. The data structure must be able to express both, so: the judge always returns an ordered ranking with per-candidate reasoning, plus an explicit `decisive: bool` the judge itself sets when it asserts one culprit stands alone. Nothing forces a single culprit; "semantically ambiguous" is a first-class, representable outcome.

**D-5. `perp analyze` does not exist yet.** There is no `cli.py`, no typer dependency — Reporter/CLI is Week-6+ and explicitly out of scope. The §4.8 offline invariant is therefore tested at the **pipeline** level (the exact call sequence a future CLI will make), not through a CLI. Stated openly rather than quietly building a CLI to satisfy the wording.

**D-6. Phase-1 judge model: `nvidia/llama-3.3-nemotron-super-49b-v1.5`** via `https://integrate.api.nvidia.com/v1`, key from `os.environ["NVIDIA_API_KEY"]` (same model that produced the corpus; config mirrors `research/week3/canary/crew_app.py:39-43`). It is a reasoning model → `max_tokens=8192` so reasoning + verdict cannot be truncated into a false "did not choose". **Asymmetric conclusion rule (controller's instruction): if nemotron picks `sa→architect` on semantics → the idea works, and a frontier model would only be cleaner. If it does not → record "неубедительно на слабой модели, перепроверить на фронтире перед тем как хоронить `--deep`" — NOT "the idea failed".**

---

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `src/perpetrator/models.py` | + `TransferMechanics`; `Event.transfer`; `LossReport.lost_spans`; `JudgedCandidate`, `JudgeVerdict` | 1, 3.1, 3.3 |
| `src/perpetrator/adapters/__init__.py` | `apply_transfer_policy` replaces two `apply_*`; `apply_outcome_policy` untouched | 1 |
| `src/perpetrator/adapters/langgraph.py` | `langgraph_transfer_policy` replaces two policies | 1 |
| `src/perpetrator/extraction/text.py` | record contiguous lost spans | 3.1 |
| `src/perpetrator/detectors/context_corruption.py` | cite what was LOST, not only what was carried | 3.2 |
| `src/perpetrator/deep/judge.py` | `JudgeClient` Protocol, `judge_candidates()`, cache | 3.3 |
| `src/perpetrator/deep/prompt.py` | pure offline prompt builder | 3.3 |
| `src/perpetrator/deep/nvidia.py` | live NIM client (only import site of `openai`) | 3.4 |
| `research/week5/capture_snapshot.py` | golden decision-surface harness | 1 |
| `research/week5/measure_cost_data.py` | D3 gate measurement | 2 |
| `research/week5/probe_judge_live.py` | Phase-1 live probe | 3.4 |

---

# TASK 1 — Consolidate transfer mechanics into one concept

**Files:**
- Create: `research/week5/capture_snapshot.py`, `research/week5/golden/detector_snapshot.json`
- Modify: `src/perpetrator/models.py`, `src/perpetrator/adapters/__init__.py`, `src/perpetrator/adapters/langgraph.py`, `src/perpetrator/extraction/__init__.py:28`, `src/perpetrator/detectors/loop.py:173`
- Modify (mechanical): `tests/test_models.py`, `tests/adapters/test_langgraph_policy_corpus_v1.py`, `tests/adapters/test_langgraph_dispatch_index_corpus_v1.py`, `tests/detectors/test_loop_dispatch_filter.py`, `tests/detectors/test_pipeline_integration.py`, `tests/extraction/test_orchestrator.py`
- Rename: `tests/adapters/test_apply_control_transfer_policy.py` + `tests/adapters/test_apply_dispatch_index_policy.py` → `tests/adapters/test_apply_transfer_policy.py` (**6 test functions in, 6 out — count preserved, assertions preserved**)
- Modify: `PERPETRATOR_SPEC.md` (new §3.6; §3.1/§4.2/§4.5 point at it instead of re-explaining)

**Interfaces:**
- Produces: `TransferMechanics(control_transfer: Literal["cycle_back","dispatch","linear"] | None, dispatch_index: int | None)`; `Event.transfer: TransferMechanics`; `apply_transfer_policy(events: list[Event], policy: Callable[[Event], TransferMechanics]) -> list[Event]`; `langgraph_transfer_policy(event: Event) -> TransferMechanics`
- Removes: `apply_control_transfer_policy`, `apply_dispatch_index_policy`, `ControlTransferPolicy`, `DispatchIndexPolicy`, `langgraph_control_transfer_policy`, `langgraph_dispatch_index_policy`, `Event.control_transfer`, `Event.dispatch_index`

- [ ] **Step 1: Capture the golden snapshot BEFORE touching any source**

Create `research/week5/capture_snapshot.py`:

```python
"""Golden decision-surface harness for the Week 5 consolidation (Task 1).

Serializes the FULL merged hypothesis output -- evidence included, not just
chains and confidences -- for every Corpus v1 trace. The consolidation is a
refactor: this file's sha256 must be identical before and after. Tests prove
the cases someone thought to write; this proves the whole surface on all 14
real traces.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

CORPUS = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus"


def snapshot() -> dict:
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
    return out


def main() -> None:
    data = snapshot()
    blob = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False)
    digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    target = Path(__file__).parent / "golden" / "detector_snapshot.json"
    if "--check" in sys.argv:
        expected = target.read_text(encoding="utf-8")
        print("MATCH" if expected == blob else "DIFFER")
        sys.exit(0 if expected == blob else 1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(blob, encoding="utf-8")
    print(f"wrote {target} sha256={digest}")


if __name__ == "__main__":
    main()
```

**Bootstrap note:** this script imports the *post-refactor* API (`apply_transfer_policy`), which does not exist yet. To capture the BEFORE snapshot, run it once with the two pre-refactor lines substituted:

```bash
cd perpetrator
# temporary BEFORE capture: three applies, old API
.venv/Scripts/python.exe - << 'PY'
import sys, json, hashlib; sys.path.insert(0, "src"); sys.path.insert(0, "../research/week5")
import capture_snapshot as cs
from perpetrator.adapters import apply_outcome_policy, apply_control_transfer_policy, apply_dispatch_index_policy
from perpetrator.adapters.langgraph import langgraph_control_transfer_policy, langgraph_dispatch_index_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.detectors import LoopDetector, ContextCorruptionDetector, merge_hypotheses
from pathlib import Path
out = {}
for trace in sorted(cs.CORPUS.glob("week2-*.json")):
    ev = parse_trace_file(trace).events
    ev = apply_outcome_policy(ev, noob_outcome_policy)
    ev = apply_control_transfer_policy(ev, langgraph_control_transfer_policy)
    ev = apply_dispatch_index_policy(ev, langgraph_dispatch_index_policy)
    g = build_graph(ev, extract_handoffs(ev))
    m = merge_hypotheses(LoopDetector().detect(g) + ContextCorruptionDetector().detect(g))
    out[trace.name] = {"loop_findings": [h.model_dump(mode="json") for h in m.loop_findings],
                       "corruption_candidates": [h.model_dump(mode="json") for h in m.corruption_candidates]}
blob = json.dumps(out, sort_keys=True, indent=2, ensure_ascii=False)
p = Path("../research/week5/golden/detector_snapshot.json"); p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(blob, encoding="utf-8")
print("BEFORE sha256:", hashlib.sha256(blob.encode()).hexdigest())
PY
```

Record the printed `BEFORE sha256` in the task's commit message. This snapshot file is the gate.

- [ ] **Step 2: Commit the before-snapshot**

```bash
git add research/week5/capture_snapshot.py research/week5/golden/detector_snapshot.json
git commit -m "test: golden detector snapshot over Corpus v1 as the Week 5 consolidation equivalence gate"
```

- [ ] **Step 3: Add `TransferMechanics` and `Event.transfer` to models.py**

Replace `models.py:63-64` (the two flat fields) — new type goes immediately above `Event`:

```python
class TransferMechanics(BaseModel):
    """How control and data reached this event: the addressing structure and
    the control-transfer type, both recovered from the framework's transfer
    mechanics (spec 3.6).

    These are ONE concept, not two fields that happen to sit together: both
    answer "how did this call get here", and both are recovered by ONE policy
    from ONE family of framework-engine attributes (for LangGraph:
    langgraph_triggers and langgraph_path, emitted by the Pregel runtime).
    They were introduced separately during Week 4 -- control_transfer to stop
    D1 firing on parallel fan-out, dispatch_index to stop D2 counting other
    siblings' records as "lost" -- and only afterwards turned out to be the
    same idea seen from two detectors.

    An empty TransferMechanics (both None) means "no opinion" -- the default
    until a caller explicitly applies a perpetrator.adapters policy. It never
    means "linear" or "not dispatched".

    Deliberately NOT part of this type: Event.outcome. That is a different
    axis -- outcome is "what happened", transfer is "how it arrived".
    """

    control_transfer: Literal["cycle_back", "dispatch", "linear"] | None = None
    dispatch_index: int | None = None
```

And in `Event`, replace the two flat fields with:

```python
    transfer: TransferMechanics = TransferMechanics()
```

(Keep `outcome` exactly where it is, untouched. Pydantic v2 deep-copies model defaults, so a shared default instance is safe — same pattern as the existing `attrs: dict[str, str] = {}`.)

- [ ] **Step 4: Collapse the two applies into one in `adapters/__init__.py`**

Delete `ControlTransferPolicy`, `apply_control_transfer_policy`, `DispatchIndexPolicy`, `apply_dispatch_index_policy` and add:

```python
TransferPolicy = Callable[[Event], TransferMechanics]


def apply_transfer_policy(events: list[Event], policy: TransferPolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment: populates
    Event.transfer from an EXPLICIT, caller-supplied policy. This function is
    core; individual policies (perpetrator.adapters.langgraph etc.) are
    framework-specific examples, never invoked automatically by Ingest or any
    detector.

    One call, not two: control_transfer and dispatch_index are one concept
    (spec 3.6, TransferMechanics) recovered from one family of engine
    attributes, so a policy that knows how to read one always knows how to
    read the other. Splitting them into two applies (Week 4) made every call
    site restate the same framework choice twice, with no way to express
    "this framework's transfer mechanics" as a single thing.

    Kept SEPARATE from apply_outcome_policy on purpose: outcome is an
    application-level fact (NoOB's tester.py), transfer is an engine-level
    one (any LangGraph app gets it free). Bundling them would force a
    LangGraph user who is not NoOB to take NoOB's outcome policy -- exactly
    the boundary spec 3.1 draws between .langgraph and .noob.
    """
    return [e.model_copy(update={"transfer": policy(e)}) for e in events]
```

Update the import to `from perpetrator.models import Event, TransferMechanics` and `__all__` to `["OutcomePolicy", "apply_outcome_policy", "TransferPolicy", "apply_transfer_policy"]`.

- [ ] **Step 5: Collapse the two LangGraph policies into one**

Replace both functions in `adapters/langgraph.py` with:

```python
def langgraph_transfer_policy(event: Event) -> TransferMechanics:
    """LangGraph-engine-level adapter (NOT NoOB-application-specific): reads
    attributes LangGraph's own Pregel runtime emits on every node execution,
    present on ANY LangGraph-based system.

    Recovers both halves of spec 3.6's TransferMechanics from the same
    attribute family:

    - control_transfer, from langgraph_triggers: distinguishes fan-out
      dispatch (Send()-based parallel siblings, NEVER a genuine repeat of the
      same call -- spec 4.5) from everything else. Honest measurement
      boundary: Pregel renders BOTH a plain add_edge() transition AND a
      conditional add_conditional_edges() routing decision identically as
      "branch:to:<target>" -- "first-ever linear call" and "genuine cycle-back
      retry" are indistinguishable from this attribute alone. This policy does
      NOT guess between them: it returns None (no opinion) for every
      branch:to: case, and claims "dispatch" only on unambiguous evidence
      (__pregel_push). D1 only needs "dispatch" excluded from repeat
      candidacy, so the partial claim suffices.
    - dispatch_index, from langgraph_path: for a Send()-dispatched node
      execution, the numeric sibling index within the dispatch batch (the 3rd
      parallel Send() target gets index 2) -- mapping 1:1, in dispatch order,
      to the position in whatever list the dispatching node's routing function
      iterated over (verified against NoOB's route_after_architect /
      route_after_fixer, spec 4.2). None for non-dispatch events (no index
      exists) or an unexpected attribute shape -- never guesses.
    """
    triggers = event.attrs.get(_TRIGGERS_ATTR, "")
    control = "dispatch" if _DISPATCH_MARKER in triggers else None

    match = _DISPATCH_INDEX_PATTERN.search(event.attrs.get(_PATH_ATTR, ""))
    index = int(match.group(1)) if match is not None else None

    return TransferMechanics(control_transfer=control, dispatch_index=index)
```

Imports become `from perpetrator.models import Event, TransferMechanics` (`Literal` is no longer needed).

- [ ] **Step 6: Update the two consumer call sites**

`extraction/__init__.py:28`:

```python
        handoff = match_structured(a, b, background, recipient_index=b.transfer.dispatch_index)
```

`detectors/loop.py:173`:

```python
        visits = [v for v in visits if v.representative.transfer.control_transfer not in ("dispatch", "linear")]
```

(`context_corruption.py` needs no change — it reads `outcome`, a different axis. That it needs no change is itself confirmation the axis split is right.)

- [ ] **Step 7: Mechanically retarget the tests — paths only, never assertions**

Create `tests/adapters/test_apply_transfer_policy.py` with all **6** functions from the two deleted files, each keeping its original assertion semantics:

```python
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, TransferMechanics
from perpetrator.adapters import apply_transfer_policy


def _event(event_id: str, agent: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent, kind=EventKind.LLM_CALL,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_apply_transfer_policy_sets_control_transfer_from_the_given_policy():
    events = [_event("a", "file_generator"), _event("b", "qa")]
    policy = lambda e: TransferMechanics(control_transfer="dispatch") if e.agent == "file_generator" else TransferMechanics()

    result = apply_transfer_policy(events, policy)

    assert result[0].transfer.control_transfer == "dispatch"
    assert result[1].transfer.control_transfer is None


def test_apply_transfer_policy_does_not_mutate_the_original_events_control_transfer():
    events = [_event("a", "file_generator")]
    apply_transfer_policy(events, lambda e: TransferMechanics(control_transfer="dispatch"))
    assert events[0].transfer.control_transfer is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_control_transfer_stays_none():
    events = [_event("a", "file_generator")]
    assert events[0].transfer.control_transfer is None


def test_apply_transfer_policy_sets_dispatch_index_from_the_given_policy():
    events = [_event("a", "file_generator"), _event("b", "qa")]
    policy = lambda e: TransferMechanics(dispatch_index=2) if e.agent == "file_generator" else TransferMechanics()

    result = apply_transfer_policy(events, policy)

    assert result[0].transfer.dispatch_index == 2
    assert result[1].transfer.dispatch_index is None


def test_apply_transfer_policy_does_not_mutate_the_original_events_dispatch_index():
    events = [_event("a", "file_generator")]
    apply_transfer_policy(events, lambda e: TransferMechanics(dispatch_index=0))
    assert events[0].transfer.dispatch_index is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_dispatch_index_stays_none():
    events = [_event("a", "file_generator")]
    assert events[0].transfer.dispatch_index is None
```

```bash
git rm tests/adapters/test_apply_control_transfer_policy.py tests/adapters/test_apply_dispatch_index_policy.py
```

Then in the remaining test files, apply **only** these substitutions (verify each diff hunk is a path change, nothing else):
- `event.control_transfer` → `event.transfer.control_transfer`; `.dispatch_index` → `.transfer.dispatch_index`
- constructor kwargs `control_transfer=X, dispatch_index=Y` → `transfer=TransferMechanics(control_transfer=X, dispatch_index=Y)`
- `apply_control_transfer_policy(ev, langgraph_control_transfer_policy)` + `apply_dispatch_index_policy(ev, langgraph_dispatch_index_policy)` (two lines) → `apply_transfer_policy(ev, langgraph_transfer_policy)` (one line)

- [ ] **Step 8: Run the full suite**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `110 passed, 1 skipped`. **If a behavioral assert had to change to get here, STOP — escalate to the controller. That is a rewrite, not a consolidation.**

- [ ] **Step 9: Run the equivalence gate**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Expected: `MATCH`, exit 0. **`DIFFER` = behavior changed = stop and diff the JSON before doing anything else.**

- [ ] **Step 10: Write the spec's one section for the concept**

In `PERPETRATOR_SPEC.md`, add **§3.6 «Механика передачи (TransferMechanics)»** after §3.5, containing: the definition; that `control_transfer` and `dispatch_index` are one concept recovered from one attribute family by one policy; the honest LangGraph measurement boundary (`branch:to:` cannot separate linear from cycle_back → `None`, never a guess); that empty = "no opinion", never "linear"; that `outcome` is a separate axis on purpose; and which consumers depend on it (D1 excludes non-`cycle_back` visits; Extraction scopes the loss denominator by `dispatch_index`).

Then **shorten, don't duplicate**: §3.1's `control_transfer` paragraph, §4.2's fan-out refinement, and §4.5's discriminator paragraph each lose their re-explanation of the mechanics and point at §3.6 instead. Keep every *measurement* in place (112 pairs / 14 traces / 0 exceptions); only the concept prose consolidates. Bump the header to v0.8 with a one-line changelog entry.

- [ ] **Step 11: Commit**

```bash
git add -A
git commit -m "refactor: consolidate control_transfer+dispatch_index into Event.transfer (TransferMechanics), one policy, one spec section

Behavior-identical: 110 tests green with mechanical path-only call-site edits,
golden 14-trace detector snapshot byte-identical (research/week5/capture_snapshot.py --check)."
```

---

# TASK 2 — D3 (cost anomaly): measure the data, then decide

**Files:**
- Create: `research/week5/measure_cost_data.py`, `research/week5/cost-data-gate.md`
- Modify: `PERPETRATOR_SPEC.md` §4.5 (record the outcome)

**Interfaces:** none — this task ships no engine code unless the gate opens.

**This is a gate, not a build.** Per the pre-flight numbers above, the expected outcome is the honest boundary the controller pre-authorized: *"D3 архитектурно готов на baseline-инфраструктуре D2, но Corpus v1 не даёт достоверных cost-данных — ждёт корпуса с реальными ценами."* That is a legitimate result, not a failure. The measurement runs anyway and rigorously, because the conclusion must rest on a reproducible artifact rather than on this plan's prose.

- [ ] **Step 1: Write the measurement script**

Create `research/week5/measure_cost_data.py`:

```python
"""D3 (cost anomaly) hard data gate -- run BEFORE any D3 code exists.

Answers exactly two questions, per the Week 5 framing:
  (a) Is cost_usd present in Corpus v1 traces at all, and is it plausible?
  (b) Does cost (or any usable proxy) give a NON-DEGENERATE distribution per
      agent-pair type -- or does D3 hit the same wall that killed D2's
      baseline-anomaly discriminator (spec 4.5 point 5: median=1.0, MAD~0.01)?

Question (b) is the one that matters: Week 4 already proved that a
baseline-relative method on degenerate distributions produces false anomalies,
and that this is a property of the DATA, not of the threshold.
"""
from __future__ import annotations

import collections
import json
import statistics
from pathlib import Path

from perpetrator.ingest import parse_trace_file

CORPUS = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus"


def main() -> None:
    traces = sorted(CORPUS.glob("week2-*.json"))
    total = 0
    with_cost = 0
    with_tokens = 0
    unreliable = 0
    max_tokens_seen: collections.Counter[str] = collections.Counter()
    tokens_out: list[int] = []
    per_agent: dict[str, list[int]] = collections.defaultdict(list)
    attr_keys: collections.Counter[str] = collections.Counter()

    for trace in traces:
        for e in parse_trace_file(trace).events:
            total += 1
            with_cost += e.cost_usd is not None
            with_tokens += e.tokens_out is not None
            unreliable += e.tokens_unreliable
            max_tokens_seen[str(e.attrs.get("gen_ai.request.max_tokens"))] += 1
            for k in e.attrs:
                attr_keys[k] += 1
            if e.tokens_out is not None:
                tokens_out.append(e.tokens_out)
                per_agent[e.agent or "unknown"].append(e.tokens_out)

    cost_like = sorted(k for k in attr_keys if any(t in k.lower() for t in ("cost", "usd", "price")))

    print(f"traces={len(traces)} events={total}")
    print(f"(a) cost_usd present: {with_cost}/{total}")
    print(f"(a) cost-like attribute keys in raw spans: {cost_like or 'NONE'}  (of {len(attr_keys)} distinct keys)")
    print(f"(b) tokens_out present: {with_tokens}/{total}; flagged unreliable: {unreliable}")
    print(f"(b) gen_ai.request.max_tokens values: {dict(max_tokens_seen)}")
    if tokens_out:
        print(f"(b) tokens_out: min={min(tokens_out)} median={statistics.median(tokens_out)} max={max(tokens_out)}")
    print("(b) per-agent tokens_out distribution (the D3 baseline would need this to be non-degenerate):")
    for agent, values in sorted(per_agent.items()):
        med = statistics.median(values)
        mad = statistics.median([abs(v - med) for v in values]) if len(values) > 1 else 0.0
        print(f"    {agent:16s} n={len(values):3d} median={med:12.1f} MAD={mad:12.1f}")

    verdict = "OPEN" if with_cost > 0 else "CLOSED"
    print(f"\nGATE: {verdict} -- {'cost data exists, proceed to (b) analysis' if with_cost else 'no cost data in Corpus v1; D3 cannot be validated against this corpus'}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it and capture the output verbatim**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/measure_cost_data.py | tee ../research/week5/cost-gate-output.txt
```

Expected, per pre-flight: `cost_usd present: 0/323`, `cost-like attribute keys: NONE (of 60 distinct keys)`, `max_tokens values: {'16384': 323}`, `tokens_out median≈163060 max≈13457816`, `unreliable=248`, `GATE: CLOSED`.

- [ ] **Step 3: SHOW THE CONTROLLER THE MEASUREMENT — do not proceed past this point unilaterally**

Present the raw output. Two branches:

- **`GATE: CLOSED` (expected):** proceed to Step 4. Write no D3 code.
- **`GATE: OPEN` (contradicts pre-flight):** stop and re-plan. D3 would then be built by reusing D2's Week-4 baseline machinery (per-pair-type distribution, leave-one-out over the rest of the corpus, robust median+MAD threshold, `N_min` guard) — but only after the (b) analysis shows non-degenerate distributions, since §4.5 point 5 already measured that this exact machinery produces up to 16 false anomalies per trace on degenerate ones.

- [ ] **Step 4: Write the boundary document**

Create `research/week5/cost-data-gate.md` covering: the two gate questions verbatim; the measured numbers; the reproduction command; the conclusion — **"D3 архитектурно готов (инфраструктура baseline-relative от D2 недели 4 переиспользуема как есть), но Corpus v1 не содержит cost-данных вовсе, а единственный прокси (токены) недостоверен на 83% событий. D3 ждёт корпуса с реальными ценами."**; and explicitly what would reopen it (a corpus from a provider that emits per-call cost, or a pricing table applied to *reliable* token counts — which this corpus does not have).

Also record the second-order finding: this is the third independent confirmation of §2's untrusted-telemetry rule (Week 1 found the 1.18M-token event; Week 4 found `unreliable` needed a flag; Week 5 finds the whole cost axis is empty). That rule has earned its place in the spec.

- [ ] **Step 5: Record the outcome in the spec**

In §4.5's *«Вычеркнуто из MVP: CostAnomalyDetector»* paragraph, append the Week-5 measurement: the detector stays struck, now for a measured reason (no cost data at all in Corpus v1, not merely small samples), pointing at `research/week5/cost-data-gate.md`. Confirm the §8 roadmap's 0.4 placement (historical ClickHouse backend) is where cost anomaly detection belongs, unchanged.

- [ ] **Step 6: Commit**

```bash
git add research/week5/measure_cost_data.py research/week5/cost-data-gate.md research/week5/cost-gate-output.txt PERPETRATOR_SPEC.md
git commit -m "docs: D3 cost gate CLOSED by measurement -- Corpus v1 has zero cost data (0/323 events), token proxy unreliable on 83%; D3 waits for a priced corpus"
```

---

# TASK 3.1 — Extraction records WHAT was lost, not only how much

**Files:**
- Modify: `src/perpetrator/models.py` (`LossReport.lost_spans`), `src/perpetrator/extraction/text.py`
- Test: `tests/extraction/test_text.py`

**Interfaces:**
- Produces: `LossReport.lost_spans: list[str]` — contiguous runs of source content that did not reach the recipient, reconstructed from the unmatched block tiles.

**Why this exists (see pre-flight #4):** §4.2 point 4 promises lost structural blocks; only `fraction_transferred` was implemented. The killer demo's own handoff reports `fraction=0.283` with `lost_fields=[]` and `lost_sections=[]` — the engine knows 72% vanished but not *what*. The judge cannot compare semantics against nothing.

**Purely additive by design:** D2's candidacy predicate is `fraction_transferred < loss_threshold or bool(lost_fields)`. `lost_spans` is a NEW field that predicate does not read, so detector behavior is unchanged — **Task 1's golden snapshot must still MATCH after this task**, and that is the check.

**Why spans, not blocks:** `_ngram_blocks` tiles text into fixed 20-char chunks. A bag of 20-char tiles (`"```markdow"`, `"n\n## Syste"`) is semantically useless to a judge. Adjacent unmatched tiles are contiguous in the source, so merging runs reconstructs readable prose — for a prefix-cut injection (§6's FAULT_INJECT) that yields one span containing the entire lost tail.

- [ ] **Step 1: Write the failing test**

Add to `tests/extraction/test_text.py`:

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

Reuse the file's existing `_event` / background helpers; if their names differ, match the file's own conventions rather than introducing new ones.

- [ ] **Step 2: Run it to verify it fails**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/extraction/test_text.py -q
```
Expected: FAIL — `LossReport` has no attribute `lost_spans`.

- [ ] **Step 3: Add the field to `LossReport`**

In `models.py`, inside `LossReport`, after `lost_sections`:

```python
    lost_spans: list[str] = []
```

And extend the class docstring with:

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

In `extraction/text.py`, add above `match_text`:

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

Then replace the block-matching section (`text.py:53-66`):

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

(The exact-substring fast path at `text.py:39-47` is already `fraction_transferred=1.0` with no spans — leave it alone.)

- [ ] **Step 5: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `112 passed, 1 skipped` (110 + the 2 new).

- [ ] **Step 6: Verify detector behavior is unchanged**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Expected: `MATCH`. This is a pure addition; if it `DIFFER`s, something read `lost_spans` that shouldn't have.

- [ ] **Step 7: Confirm the killer demo now has judgeable material**

```bash
cd perpetrator && .venv/Scripts/python.exe - << 'PY'
import sys; sys.path.insert(0, "src")
from pathlib import Path
from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.extraction import extract_handoffs
from perpetrator.ingest import parse_trace_file
events = parse_trace_file(Path("../research/week2/corpus/week2-fix-4-wordcount-inject.json")).events
events = apply_transfer_policy(apply_outcome_policy(events, noob_outcome_policy), langgraph_transfer_policy)
by = {e.id: e for e in events}
for h in extract_handoffs(events, text_similarity_threshold=0.15):
    if by[h.from_event_id].agent == "sa" and by[h.to_event_id].agent == "architect":
        print("fraction:", round(h.loss_report.fraction_transferred, 3), "spans:", len(h.loss_report.lost_spans))
        for s in h.loss_report.lost_spans[:3]:
            print("  LOST:", repr(s[:200]))
        break
PY
```
Expected: `fraction: 0.283`, at least one span, and the printed text must be recognizable prose from SA's spec — ideally containing the auth material the injection cut. **If the spans are unreadable shards or empty, stop: Task 3 has no input and the block-tiling approach needs rethinking before going further.**

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "feat(extraction): record contiguous lost spans in LossReport -- closes spec 4.2 p4's unimplemented half

fraction_transferred said how much vanished, never what. Purely additive:
D2's candidacy predicate doesn't read lost_spans, golden snapshot MATCHes."
```

---

# TASK 3.2 — D2 cites what was LOST (declared behavior change)

**Files:**
- Modify: `src/perpetrator/detectors/context_corruption.py`
- Test: `tests/detectors/test_context_corruption.py`
- Regenerate: `research/week5/golden/detector_snapshot.json`

**Interfaces:**
- Produces: each `context_corruption` hypothesis carries an additional `Evidence(event_id=<from>, field="lost_content", quote=<lost material>)`.

**This task intentionally changes behavior — the only one this week that does.** It is separated from Tasks 1 and 3.1 precisely so their equivalence gates stay meaningful.

**Why it's a fix, not a hack:** §3.4 makes evidence mandatory so a human can verify the claim. D2's claim is *"this handoff lost content, and a failure followed"* — but its evidence cites `carried_content`, i.e. what successfully transferred. A reader cannot check the loss claim from the evidence supporting it. That is a pre-existing evidence gap. Closing it also hands the judge (Task 3.3) exactly the material it needs, with no re-extraction and no coupling of `perpetrator.deep` to D2's internals.

- [ ] **Step 1: Write the failing test**

Add to `tests/detectors/test_context_corruption.py` (following the file's existing fixture style):

```python
def test_d2_evidence_cites_what_was_lost_not_only_what_was_carried():
    # D2's claim is about LOSS; evidence that shows only the carried content
    # cannot substantiate it (spec 3.4: evidence must let a reader verify).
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
Expected: FAIL — `assert 'lost_content' in {'outputs', 'outcome'}`.

- [ ] **Step 3: Emit the evidence**

In `context_corruption.py`, build the lost material and append one `Evidence` (replacing the current two-item `evidence=[...]` list):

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

and pass `evidence=evidence` to the `RootCauseHypothesis(...)` call.

- [ ] **Step 4: Run the tests**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `113 passed, 1 skipped`.

- [ ] **Step 5: Regenerate the snapshot and inspect the diff deliberately**

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check   # expect DIFFER
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py
git diff --stat research/week5/golden/detector_snapshot.json
```
**Verify by reading the diff that ONLY `evidence` arrays grew** — no `chain`, `confidence`, or `failure_type` may move. If any of those changed, this task did more than it claimed: stop.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "fix(D2): cite the lost content, not only the carried content

D2 accuses a loss while its evidence showed what transferred -- a reader
couldn't verify the claim from it (spec 3.4). Declared behavior change:
snapshot regenerated, evidence arrays only; chains/confidences unmoved."
```

---

# TASK 3.3 — The judge: offline core (prompt, models, cache, orchestration)

**Files:**
- Create: `src/perpetrator/deep/__init__.py`, `src/perpetrator/deep/prompt.py`, `src/perpetrator/deep/judge.py`
- Modify: `src/perpetrator/models.py` (verdict models)
- Test: `tests/deep/__init__.py`, `tests/deep/test_prompt.py`, `tests/deep/test_judge.py`

**Interfaces:**
- Consumes: `MergeResult.corruption_candidates` (Task 1 unchanged), `CausalGraph`, `Evidence(field="lost_content")` (Task 3.2)
- Produces:
  - `JudgedCandidate(candidate_id: str, rank: int, semantic_relevance: float, reasoning: str)`
  - `JudgeVerdict(ranked: list[JudgedCandidate], decisive: bool, abstention_reason: str | None, model: str, cached: bool)`
  - `class JudgeClient(Protocol): def complete(self, prompt: str) -> str: ...`
  - `build_judge_prompt(candidates: list[RootCauseHypothesis], failure_description: str) -> str`
  - `candidate_id(candidate: RootCauseHypothesis) -> str` (returns `"<chain[0]>-><chain[1]>"`)
  - `lost_content_of(candidate: RootCauseHypothesis) -> str`
  - `judge_candidates(candidates: list[RootCauseHypothesis], failure_description: str, client: JudgeClient, cache: dict[str, str] | None = None, model: str = "") -> JudgeVerdict`

**Ranking is the primitive (decision D-4).** The judge always ranks; `decisive=True` is the judge's own explicit assertion that rank 1 stands alone. "Semantically ambiguous" is representable, not squeezed into a fake single culprit.

**Token economy is satisfied by construction (§3.3).** D2 only emits candidates whose handoff causally reaches a downstream failure — "судятся только рёбра на пути к отказу" is already true of its output; the judge doesn't need a second filter and must not invent one. The judge is called once per candidate SET (not per candidate), because the task *is* comparative; the cache key is a hash over the payload material of the whole request. **This generalizes §3.3's per-pair caching to a set and must be written down in the spec (Task 3.6), not left as an undocumented deviation.**

- [ ] **Step 1: Write the failing prompt test**

Create `tests/deep/__init__.py` (empty) and `tests/deep/test_prompt.py`:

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

    prompt = build_judge_prompt(candidates, failure_description="QA: 7/12 tests failed, no authorization layer")

    assert "AUTH SPEC: bearer tokens required" in prompt
    assert "COLOR: buttons are blue" in prompt
    assert "c1_from" in prompt and "c2_from" in prompt
    assert "7/12 tests failed" in prompt


def test_prompt_is_deterministic_for_the_same_input():
    candidates = [_candidate("c1", "x" * 30), _candidate("c2", "y" * 30)]
    assert build_judge_prompt(candidates, failure_description="f") == build_judge_prompt(candidates, failure_description="f")


def test_prompt_permits_an_ambiguous_answer():
    # The judge must be told it may decline to isolate one culprit -- forcing
    # a single answer would manufacture the confidence D2 was redefined for
    # NOT having (spec 4.5).
    prompt = build_judge_prompt([_candidate("c1", "z" * 30)], failure_description="f")
    assert "decisive" in prompt
```

- [ ] **Step 2: Run to verify failure**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/deep/test_prompt.py -q
```
Expected: FAIL — `ModuleNotFoundError: No module named 'perpetrator.deep'`.

- [ ] **Step 3: Implement the prompt builder**

Create `src/perpetrator/deep/__init__.py`:

```python
"""The --deep semantic layer (spec 3.3 / 4.5): an LLM judge that picks among
D2's deterministic corruption candidates by MEANING.

Nothing in this package is imported by the default analysis path. `perp
analyze` without --deep performs zero network calls (spec 4.8) -- enforced by
tests/deep/test_offline_by_default.py, not by convention.
"""
```

Create `src/perpetrator/deep/prompt.py`:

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
    pair, which is exactly what chain[0]/chain[1] hold for every D2
    hypothesis (context_corruption.py builds chain = [from] + path_from_to)."""
    return f"{candidate.chain[0]}->{candidate.chain[1]}"


def lost_content_of(candidate: RootCauseHypothesis) -> str:
    """The material D2 cited as lost (Task 3.2's Evidence field)."""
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

Create `tests/deep/test_judge.py`:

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
    # If the LLM cannot isolate one, that IS the result (corruption is
    # semantically ambiguous) -- spec 4.5. Never collapse it to rank 1.
    candidates = [_candidate("c1", "A"), _candidate("c2", "B")]
    verdict = judge_candidates(candidates, "QA failed", FakeClient(_AMBIGUOUS))

    assert verdict.decisive is False
    assert verdict.abstention_reason == "both plausibly explain the failure"
    assert len(verdict.ranked) == 2


def test_judge_caches_verdicts_by_payload_hash_and_does_not_call_twice():
    # Token economy (spec 3.3): identical payload material must never be
    # judged twice.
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
    # A weak/reasoning model may wrap or truncate its JSON. That is an
    # honest "no verdict", never a fabricated one.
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

Append to `models.py`:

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
    not the other way round. D2 was redefined in Week 4 as a candidate
    generator precisely because context corruption is relative/semantic and
    five deterministic discriminators each failed to isolate one culprit.
    If the judge cannot isolate one either, that is a real finding about the
    trace (the corruption is semantically ambiguous), and this model must be
    able to say so: decisive=False with an abstention_reason. Forcing rank 1
    into "the answer" would re-manufacture exactly the false certainty the
    unranked corruption_candidates set (spec 4.6) exists to avoid.
    """

    ranked: list[JudgedCandidate] = []
    decisive: bool = False
    abstention_reason: str | None = None
    model: str = ""
    cached: bool = False
```

- [ ] **Step 8: Implement the judge**

Create `src/perpetrator/deep/judge.py`:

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
    so the provider stays a reversible decision -- swapping NVIDIA NIM for a
    frontier model is a new class here and nothing else."""

    def complete(self, prompt: str) -> str: ...


def _cache_key(prompt: str) -> str:
    """Spec 3.3 caches verdicts "по хэшу пары payload'ов". The judge is called
    once per candidate SET rather than per pair -- the task is comparative,
    ranking N candidates against one failure -- so the key hashes the whole
    request's payload material instead of one pair's. Same principle
    (identical payloads are never judged twice), generalized to a set; this
    deviation is written into spec 3.3, not left implicit."""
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

    Token economy (spec 3.3) holds by construction, not by a second filter:
    D2 only emits candidates whose handoff causally reaches a downstream
    failure, so "судятся только рёбра на пути к отказу" is already true of
    this input. Verdicts are cached by payload hash. Never called from the
    default analysis path (spec 4.8).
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
Expected: `122 passed, 1 skipped` (113 + 3 prompt + 6 judge).

- [ ] **Step 10: Commit**

```bash
git add -A
git commit -m "feat(deep): offline judge core -- prompt builder, ranking-first verdict, payload-hash cache

Ranking is the primitive; decisive is the flagged special case. Ambiguity is
representable (spec 4.5). Zero network in this commit: JudgeClient is a
Protocol, every test uses a fake."
```

---

# TASK 3.4 — Phase 1: the live gate on the killer demo

**Files:**
- Create: `src/perpetrator/deep/nvidia.py`, `research/week5/probe_judge_live.py`, `research/week5/fixtures/killer_demo_verdict.json`, `research/week5/deep-judge-gate.md`
- Modify: `perpetrator/pyproject.toml` (optional extra `deep`)

**Interfaces:**
- Produces: `NvidiaJudgeClient(model: str, max_tokens: int, temperature: float)` implementing `JudgeClient`

**This is the gate. Measure live first, then freeze — the mock consumes the measurement, it does not replace it.**

**Secrets:** the key is read via `os.environ["NVIDIA_API_KEY"]` and never printed, logged, or written to the fixture. Do not open `.env`. If the variable is not set in the shell, ask the controller to run the probe themselves with `! <command>` rather than trying to source the file.

- [ ] **Step 1: Add the optional extra**

In `perpetrator/pyproject.toml`:

```toml
[project.optional-dependencies]
dev = ["pytest>=8.0", "ruff>=0.5", "mypy>=1.10"]
fuzzy = ["datasketch>=1.6"]
deep = ["openai>=1.0"]
```

```bash
cd perpetrator && .venv/Scripts/python.exe -m pip install "openai>=1.0"
```

- [ ] **Step 2: Implement the live client**

Create `src/perpetrator/deep/nvidia.py`:

```python
from __future__ import annotations

import os

_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "nvidia/llama-3.3-nemotron-super-49b-v1.5"


class NvidiaJudgeClient:
    """JudgeClient against NVIDIA NIM's OpenAI-compatible endpoint -- the same
    provider and model that produced Corpus v1 (research/week3/canary/
    crew_app.py:39-43), so the judge runs on infrastructure that already has
    credentials rather than introducing a new billing relationship.

    The ONLY import site of `openai` in the codebase, and it is imported
    lazily inside __init__ so that importing perpetrator.deep -- let alone
    the default analysis path -- never pulls in an HTTP stack (spec 4.8).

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

Create `research/week5/probe_judge_live.py`:

```python
"""Phase 1 of the --deep gate: ONE live LLM call on the killer demo.

Does the judge pick sa->architect out of D2's 7 candidates on MEANING alone --
the injected truncation that cost the auth spec -- when the deterministic
confidence ranking puts it 6th of 7?

Run once, by hand, with NVIDIA_API_KEY in the environment. Its answer is
recorded as a fixture so that every later run is offline and deterministic.
The fixture consumes this measurement; it does not stand in for it.

Never prints or stores the API key.
"""
from __future__ import annotations

import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.deep.nvidia import DEFAULT_MODEL, NvidiaJudgeClient
from perpetrator.deep.prompt import candidate_id
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

TRACE = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus" / "week2-fix-4-wordcount-inject.json"
FIXTURE = Path(__file__).parent / "fixtures" / "killer_demo_verdict.json"


def failure_description(graph, candidates) -> str:
    """The downstream failure the judge compares the lost content against:
    the QA event's own failure report, quoted from the trace."""
    failure_id = candidates[0].chain[-1]
    failure = graph.events_by_id[failure_id]
    return "\n".join(m.content for m in failure.inputs.messages)[:4000]


def main() -> None:
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, noob_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates

    by_id = graph.events_by_id
    print(f"D2 produced {len(candidates)} corruption candidates (deterministic, unranked):")
    for c in candidates:
        src, dst = by_id[c.chain[0]], by_id[c.chain[1]]
        print(f"  {candidate_id(c):40s} {src.agent:16s} -> {dst.agent:16s} confidence={c.confidence:.3f}")

    client = NvidiaJudgeClient(model=DEFAULT_MODEL, max_tokens=8192, temperature=0.0)
    cache: dict[str, str] = {}
    verdict = judge_candidates(candidates, failure_description(graph, candidates), client, cache=cache, model=DEFAULT_MODEL)

    print("\n=== JUDGE VERDICT ===")
    print(f"decisive: {verdict.decisive}")
    print(f"abstention_reason: {verdict.abstention_reason}")
    for jc in verdict.ranked:
        src = by_id[jc.candidate_id.split('->')[0]]
        print(f"  rank {jc.rank}  relevance {jc.semantic_relevance:.2f}  {src.agent:16s}  {jc.candidate_id}")
        print(f"      {jc.reasoning}")

    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    raw = next(iter(cache.values()))
    FIXTURE.write_text(json.dumps({"model": DEFAULT_MODEL, "raw_response": raw}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nrecorded fixture -> {FIXTURE}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Confirm the key is available, then run the probe ONCE**

```bash
cd perpetrator && .venv/Scripts/python.exe -c "import os; print('NVIDIA_API_KEY set:', bool(os.environ.get('NVIDIA_API_KEY')))"
```
If `False`: ask the controller to run the probe via `! <command>` in a shell where `.env` is loaded. Never read `.env` to work around this.

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/probe_judge_live.py 2>&1 | tee ../research/week5/deep-gate-output.txt
```

- [ ] **Step 5: SHOW THE CONTROLLER THE LIVE RESULT — this is the gate**

Present the verbatim output: the 7 candidates with their deterministic confidences, and the judge's ranking with reasoning. Classify the outcome by the controller's **asymmetry rule**:

- **Judge ranks `sa->architect` first on semantics** (ideally `decisive=True`, citing the lost auth material against QA's auth failure) → **the idea works**; a frontier model would only sharpen it. Proceed to Task 3.5.
- **Judge picks something else, or flails** → **INCONCLUSIVE, not refuted.** Record verbatim: *«неубедительно на слабой модели, перепроверить на фронтире перед тем как хоронить `--deep`»*. Before concluding even that, rule out the two measurement artifacts: (i) the response was truncated (reasoning ate the budget → raise `max_tokens`, rerun); (ii) `temperature=0.0` sent the reasoning model into a degenerate repeat (→ NVIDIA's recommended `temperature=0.6, top_p=0.95`, rerun, and note in the findings that determinism then comes from the fixture, not the model). A weak model's negative result is NOT recorded as the idea failing.
- **Judge answers `decisive=False` with a coherent ambiguity reason** → a real finding in its own right (the corruption is semantically ambiguous), and per the controller: do not tune it into a single culprit.

- [ ] **Step 6: Write the gate document**

Create `research/week5/deep-judge-gate.md`: the question; the 7 candidates with confidences (showing `sa→architect` at 0.455, 6th of 7); the exact prompt; the model/params; the verbatim verdict; the outcome classified per the asymmetry rule; and the note that the fixture holds nemotron's answer and may be re-recorded against a frontier model later without touching judge code (`JudgeClient` exists for exactly that).

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "feat(deep): live NVIDIA judge client + Phase-1 killer-demo gate, verdict recorded as fixture"
```

---

# TASK 3.5 — Phase 2: the fixture-replay regression test

**Files:**
- Test: `tests/deep/test_killer_demo_verdict.py`

**Interfaces:** consumes `research/week5/fixtures/killer_demo_verdict.json`

- [ ] **Step 1: Write the test**

```python
import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

ROOT = Path(__file__).resolve().parents[3]
TRACE = ROOT / "research" / "week2" / "corpus" / "week2-fix-4-wordcount-inject.json"
FIXTURE = ROOT / "research" / "week5" / "fixtures" / "killer_demo_verdict.json"


class RecordedClient:
    """Replays the Phase-1 live measurement (research/week5/deep-judge-gate.md).
    This is the measurement CONSERVED, not simulated: the string returned here
    is exactly what nemotron said when asked this question for real."""

    def __init__(self, raw: str):
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def test_judge_picks_the_injected_sa_to_architect_corruption_out_of_d2s_candidate_set():
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, noob_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates

    assert len(candidates) > 1, "the whole point is choosing among several candidates"

    verdict = judge_candidates(candidates, "unused -- RecordedClient replays the Phase-1 prompt's answer",
                               RecordedClient(recorded["raw_response"]), model=recorded["model"])

    assert verdict.ranked, "the recorded verdict must parse into a ranking"
    top = verdict.ranked[0]
    src = graph.events_by_id[top.candidate_id.split("->")[0]]
    dst = graph.events_by_id[top.candidate_id.split("->")[1]]
    assert (src.agent, dst.agent) == ("sa", "architect"), (
        f"judge ranked {src.agent}->{dst.agent} first; the injected corruption is sa->architect"
    )
    assert top.reasoning, "a verdict without reasoning is not evidence (spec 3.4)"
```

**If Phase 1 came back INCONCLUSIVE**, this test asserts what was actually measured instead (e.g. `verdict.decisive is False and verdict.abstention_reason`), with a comment naming the boundary and pointing at `deep-judge-gate.md`. **Never assert an outcome the live run did not produce.**

- [ ] **Step 2: Run the whole suite**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Expected: `123 passed, 1 skipped`.

- [ ] **Step 3: Commit**

```bash
git add -A
git commit -m "test(deep): replay the Phase-1 killer-demo verdict offline as a regression"
```

---

# TASK 3.6 — The offline invariant + spec

**Files:**
- Test: `tests/deep/test_offline_by_default.py`
- Modify: `PERPETRATOR_SPEC.md` (§3.3, §4.5), `research/week5/deep-judge-gate.md`

**Interfaces:** none

**Scope honesty (decision D-5):** `perp analyze` does not exist yet — no `cli.py`, no typer. The invariant is asserted on the exact pipeline a future CLI will call.

- [ ] **Step 1: Write the test**

```python
"""Spec 4.8: "Ноль сетевых вызовов в дефолтном режиме -- заявленное свойство,
проверяемое тестом." This is that test.

Note (Week 5): `perp analyze` does not exist yet -- Reporter/CLI is Week 6+.
This asserts the invariant on the exact pipeline the CLI will call, which is
where the property actually has to hold. When the CLI lands, it should be
added to this test, not replace it.
"""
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
    # The deep package may be imported (it's pure Python) but must never be
    # REACHED by the default path -- and importing it must not pull an HTTP
    # stack in either (NvidiaJudgeClient imports openai lazily, inside __init__).
    import perpetrator.deep.judge  # noqa: F401
    import perpetrator.deep.nvidia  # noqa: F401
    import perpetrator.detectors.context_corruption as d2

    source = Path(d2.__file__).read_text(encoding="utf-8")
    assert "perpetrator.deep" not in source, "D2 must not reach into the judge -- --deep is opt-in (spec 4.8)"
```

- [ ] **Step 2: Run it**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest tests/deep/test_offline_by_default.py -q
```
Expected: 2 passed. If a network call is attempted, the fixture fails loudly and that is a real §4.8 bug — fix the leak, never the test.

- [ ] **Step 3: Update the spec**

- **§3.3**, where `--deep` is described: promote it from a roadmap line to the implemented, flag-gated layer. Record: ranking is the primitive and `decisive` the flagged special case (with the Phase-1 measurement as the reason); the caching deviation (per candidate-SET payload hash, not per pair, because the task is comparative) stated explicitly; token economy holding by construction via D2's output; and the judge's dependency being one narrow `JudgeClient` Protocol so the provider is reversible.
- **§4.5**, D2's paragraph: replace "left to a future `--deep` LLM-judge feature" with what was measured — the judge's Phase-1 result on the killer demo, classified per the asymmetry rule, linking `research/week5/deep-judge-gate.md`.
- **§4.2 point 4:** note that `lost_spans` now implements the "потерянные блоки" half (Task 3.1) and that `lost_sections` (true structural sections) remains unimplemented.
- Header: bump to v0.8, one changelog line covering all three tasks.

- [ ] **Step 4: Final full run and commit**

```bash
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Expected: `125 passed, 1 skipped`; snapshot `MATCH` (unchanged since Task 3.2's declared regeneration).

```bash
git add -A
git commit -m "test: zero-network invariant for the default path (spec 4.8) + spec v0.8 for Week 5"
```

---

## Out of scope this week (do not touch)

Reporter (rich/`--json`/`--dot`), `--redact`, README, packaging/PyPI, corpus expansion to 30+, historical storage/ClickHouse, `perp diff`, embedding edges, merge tie-breakers (tracked debt, `research/week4/merge-tiebreakers-debt.md`), the D2 `shortest_path` confidence-blindness debt.

## Known debt this plan deliberately does not pay

- **`lost_sections` stays unimplemented** — real markdown/structural section detection. `lost_spans` covers the judge's need; sections would be a second mechanism with nothing yet demanding it.
- **`_root_to_node_path` / `shortest_path` confidence-blindness** (Week 4 debt) — untouched, still tracked.
- **§5.2 byte-identical JSON** is asserted but not yet proven across interpreter runs for detector output. Measured incidentally while designing Task 1's gate: output is stable across `PYTHONHASHSEED=0,1,2` (identical sha256 over the 66-hypothesis decision surface), so no bug is known — but `nx.connected_components` returns sets, and set iteration order is a latent risk worth a dedicated test when Reporter lands.
