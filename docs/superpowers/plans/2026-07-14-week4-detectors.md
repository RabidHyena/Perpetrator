# Week 4 — Graph Builder + D1 LoopDetector + D2 ContextCorruptionDetector + Merge Layer

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Graph Builder (`PERPETRATOR_SPEC.md` §4.4), D1 LoopDetector and D2 ContextCorruptionDetector (§4.5), and the hypothesis merge layer (§4.6), and validate all three against Corpus v1 (`research/week2/corpus/`).

**Scope note — deviation from spec §7's table:** the spec's original 6-week table splits this work as Week 4 = Graph Builder + D1 + merge, Week 5 = D2 + Reporter + redaction. Per the controller's explicit instruction, this plan consolidates D2 into Week 4 alongside D1 (D2 only needs Extraction's `loss_report`s, which have existed since Week 3 — there is no dependency reason to wait), leaving Week 5 as Reporter + redaction + corpus expansion to 30+. D1 is sequenced and resourced first per instruction: it stands on 7 already-labeled, already-captured loop traces and can be checked against real data immediately; D2 depends on Extraction's loss reports and injected-fault traces and is built second, with deliberately less design depth per the controller's instruction — except for the failure-signal question below, which the controller gated explicitly and which is now resolved architecturally, in the spec, not just in this plan.

**Revision note (this version):** this plan was reviewed and returned with 5 required changes before implementation starts. Point 1 was a hard gate ("show the resolution before Task 9/D2"); it required an actual architecture decision, now made and **already applied to `PERPETRATOR_SPEC.md` §3.1/§3.3/§4.5** (not deferred to a post-implementation changelog). Points 2-5 are incorporated into the design section and task bodies below. Nothing in this plan has been implemented yet — Tasks 1-8 (D1's path) are unblocked and may start; Task 9 onward (D2) requires the outcome-signal resolution below, which is now in place.

**Architecture:** `perpetrator/src/perpetrator/graph/` builds a `CausalGraph` (thin wrapper around `networkx.DiGraph`) from `list[Event] + list[Handoff]` per §4.4 (structural → data_flow → temporal edge priority), and exposes `path_confidence()` — the shared min-over-edges primitive both detectors use for chain confidence (§3.4), with an explicit exception for temporal-only paths (§3.3, see point 4 below). `perpetrator/src/perpetrator/adapters/` is a new, deliberately separate package: a generic `apply_outcome_policy()` mechanism plus framework-specific policies (starting with exactly one, `noob_outcome_policy`), resolving the failure-signal gate (point 1 below). `perpetrator/src/perpetrator/detectors/` implements the `Detector` protocol (§4.5) with `loop.py` (D1) and `context_corruption.py` (D2), plus `merge.py` (§4.6) for Jaccard-based hypothesis deduplication and ranking. New pydantic models (`Evidence`, `RootCauseHypothesis`, plus a new `Event.outcome` field) are added to `models.py` per §3.1/§3.4.

---

## Point 1 (gate): the D2 failure-signal problem, resolved before Task 9

**The problem, as confirmed by direct measurement, not assumption:** D2 needs to know when a downstream event "failed." Every trace in Corpus v1 — all 14, including the real QA failure caused by the injected defect in `week2-fix-4-wordcount-inject.json` and the genuine network failure in `week2-run-4-tictactoe.json` (`hard_error`) — shows `Event.status == "ok"` for every single event. `status` is derived from `gen_ai.response.finish_reasons` (`schema_v1.py`), a real and correctly-scoped signal for LLM/API-level failure — it's just that in agentic pipelines, the failure that matters is almost always a **business-logic verdict inside message content** (a QA agent's report, a critic's rejection), which never touches that OTel attribute. A `ContextCorruptionDetector` built strictly on `status` is logically correct and provably fires on synthetic fixtures, but cannot fire on a single real trace in this corpus — the killer demo (§6: SA truncates spec → QA fails) would not be reproducible.

**Is there a generalizable, cross-framework fix?** No — checked, not assumed:
- OTel GenAI semconv has no standard "application outcome" attribute; it covers request/response mechanics, not business semantics.
- A generic content heuristic (scan JSON output for conventionally-named fields like `passed`/`success`/`ok`) was considered and rejected: there is no standard schema for "verdict" JSON across frameworks, and even *within* this single corpus, Extraction's own baseline (`research/week3/extraction-baseline.md`) already hit one QA verdict that failed to parse as JSON at all. A heuristic fragile enough to break on this project's own data is not a foundation for a "generalized" mechanism — it would just be a differently-shaped guess.
- **Conclusion: outcome derivation is inherently framework/app-specific. There is no honest generic algorithm here — only an honest pluggable one.**

**Resolution — an explicit adapter layer, not a heuristic, and not baked into Ingest:**
1. `Event` gains one new field: `outcome: Literal["success", "failure"] | None = None` (§3.1, already added to the spec). `None` means "no opinion" — never silently "success."
2. A new, generic, framework-agnostic function: `apply_outcome_policy(events: list[Event], policy: Callable[[Event], str | None]) -> list[Event]` (`perpetrator.adapters`) — this is the *mechanism*, and it is core.
3. Exactly one *policy* ships this week: `noob_outcome_policy` (`perpetrator.adapters.noob`) — explicitly labeled, in both code and spec, as a framework-specific example, never imported by `perpetrator.ingest` or any detector automatically. Callers (tests, eventually the CLI) opt in explicitly.
4. D2 reads `event.status != "ok" or event.outcome == "failure"` — it never computes `outcome` itself, never parses content, and works identically whether or not a caller applied a policy.

**Is the NoOB policy itself reliable, or another guess?** Checked directly against the ground truth, not assumed: NoOB's `qa` node only ever issues one specific LLM call — system prompt containing `"You are a QA Engineer writing a failure report. The project DID NOT pass..."` — when a real QA run has already failed; a passing QA run never reaches this call at all. Measured the presence/absence of this exact call across **all 14 Corpus v1 traces** against their manifest labels:

| Trace class | Has the qa failure-report call? |
|---|---|
| all 7 `code_fixer_loop_truncated` | Yes (7/7) |
| both `startup_timeout_truncated` | Yes (2/2 — these did reach a real QA failure before timing out, per their own manifest notes) |
| `positive_fix_injected` (`week2-fix-4-wordcount-inject.json`) | **Yes** — this is the killer-demo trace |
| `injected_defect_absorbed_stub_qa` (negative control) | No |
| both `stub_qa_pass` | No (2/2) |
| `hard_error` | No (pipeline died before QA) |

Zero false positives, zero false negatives against all 14 ground-truth labels. This is real evidence, not an assumption — but it is still explicitly a NoOB/`tester.py`-specific string match (fragile to a prompt-wording change), which is exactly why it lives in `perpetrator.adapters.noob`, not `perpetrator.ingest`.

**Does this actually make D2 fire on the killer-demo trace, end to end?** Verified directly, including point 4's temporal-chain fix below: with `noob_outcome_policy` applied and the graph built from **real, default-threshold** `extract_handoffs()` output (not an empty handoff list), the real QA-failure event in `week2-fix-4-wordcount-inject.json` **is reachable** from the `architect` event that received the truncated spec. The path mixes 2 temporal edges and 2 data_flow edges — not purely temporal — so per point 4's rule below it *is* an assertable chain, at a confidence of **~0.2** (the temporal hops are the bottleneck). D2 fires, honestly, at low confidence, on the real trace. This is a materially better outcome than the previous draft's "documented limitation, does not fire" — see Task 10.

---

## Point 3: product decision — does D1 firing on the legitimate N=2 trace ship as-is?

**Decision: yes, ship as designed (fire at capped-low confidence), not gated behind a truncation-adjacency signal.** Made explicitly here, not left as a test detail:

- The alternative the controller floated — require a corroborating "trace was cut off near the repeat" signal before firing at N=2 — was checked against what `Event` can actually provide, during D1's original design (not re-derived here): there is no field, anywhere in `Event`, that distinguishes "this trace ended because the pipeline succeeded" from "this trace ended because it was externally truncated." (Confirmed on `week2-run-4-tictactoe.json`'s `hard_error`: even a genuine mid-pipeline network failure shows every captured event at `status="ok"`.) A "truncation-adjacency" requirement cannot be implemented today — it would silently gate D1's only firing threshold behind a signal that does not exist in the data, which would suppress *every* N=2 hit, including the two genuinely pathological ones (`week2-run-3-wordcount.json`, `week2-run-8-expense.json`).
- Suppressing N=2 entirely defeats D1's purpose: N=2 is the *only* threshold with any real positive example in Corpus v1 (§ design section, Task 7/8). A detector that never fires on its only available positive examples is not a shipped detector.
- The chosen mitigation — confidence capped at ≤0.4 at N=2, rising only past what's ever been legitimately observed — is not a workaround, it is spec §3.4's own philosophy applied honestly: "never 'cause', always 'hypothesis + confidence + evidence'." A low-confidence, clearly-hedged hit on a healthy trace is a correct behavior for a detector that has been told, truthfully, that it cannot yet tell the two cases apart. Reporter (Week 5) surfaces confidence prominently; a 0.35-confidence "loop" hypothesis sitting below higher-confidence hypotheses (or alone, clearly hedged) is materially different from a false alarm presented as fact.
- This is recorded as a real, load-bearing limitation in `research/week4/loop-threshold-calibration.md` (Task 8), not smoothed over.

## Point 4: temporal edges and hypothesis chains — code now matches spec

**The gap, as the controller identified it:** §3.3 already states a temporal edge "never forms a chain by itself" (`confidence ≤ 0.2, никогда не образует цепочку сама по себе`), but the original D1 code (`_root_to_node_path` + naive `_chain_edge_confidence`) could walk a path made *entirely* of temporal edges and report its 0.2 as a real chain confidence — contradicting the spec's own rule.

**Resolution, and the reading of "never forms a chain by itself" that the fix encodes:** a chain consisting *entirely* of temporal edges asserts nothing (no other edge exists to substantiate it) and must not be used to build a hypothesis. A chain that *mixes* temporal and non-temporal edges is not banned — spec §3.4's own `min()`-over-edges rule already handles it correctly, dragging the chain's confidence down to ≤0.2 to honestly reflect the weak link, rather than requiring a separate carve-out. This distinction is not theoretical: it is exactly what makes the killer demo (point 1) work — the real path from the corrupted handoff to the real QA failure mixes temporal and data_flow edges, and firing on it at confidence 0.2 (not refusing to fire, and not fabricating a higher number) is the correct behavior under this reading.

**A second, independent bug found while verifying this end to end:** the original `build_graph`'s temporal fallback (`if g.in_degree(cur.id) == 0`) checks a node's *overall* in-degree, not the specific `(prev, cur)` pair. Measured directly: when a real `data_flow` handoff happens to land on a node from some unrelated earlier event, that node's in-degree becomes nonzero *before* the temporal-fallback pass runs, which silently skips connecting it to its true chronological predecessor at all — fragmenting the chronological backbone into disconnected pieces elsewhere in the same trace. Confirmed on `week2-fix-4-wordcount-inject.json`: with real default-threshold handoffs included, the architect→QA-failure path was **unreachable** under the old rule and **reachable** (via the mixed temporal/data_flow path above) once the rule was corrected to check the specific pair (`if not g.has_edge(prev.id, cur.id)`). Both fixes are in Task 4.

## Point 5: merge tie-breakers — recorded as debt, not as solved

Task 11's `merge_hypotheses` still only implements confidence-descending ranking (Jaccard dedup is fully implemented); specificity-of-failure-type and root-proximity-to-trace-start (spec §4.6's other two ranking factors) are not implemented, because Corpus v1 never produces two same-confidence hypotheses to validate a tie-breaker against. This is unchanged from the previous draft **in substance**, but the framing is corrected per instruction: it is **tracked debt to revisit when Corpus v2 (Week 5, 30+ traces) can produce a real tie**, not a closed design decision. Recorded in a new `research/week4/merge-tiebreakers-debt.md` (Task 11, Step 6), not just as an inline code comment.

---

**D1 design, verified against Corpus v1 before writing any detection code (controller's explicit requirement):**
1. **Signature is per node-visit, not per raw `Event`.** NoOB's `qa`/`code_fixer`/`reflect` nodes run internal multi-turn tool-use (ReAct) scaffolds — confirmed empirically: `week2-run-8-expense.json`'s first `qa` visit produces 3 raw `Event`s sharing one `parent_id` and an *identical* last-user-message (the static architecture context), differing only in tool-call/assistant content. A signature keyed on raw `Event`s would count this as 3 repeats of nothing. D1 groups `Event`s by `parent_id` into node-visits first (verified: NoOB's OTel span nesting puts one parent span per LangGraph node execution), then derives the visit's normalized core from its first `Event`.
1a. **Exact-match hashing of that normalized core does not work — measured directly, not assumed.** The first design (hash the verbatim last-user-message with `xxhash`, group by exact hash equality) was checked against the two traces that actually contain a genuine repeat before being written into detection code, and it fails completely: `week2-run-3-wordcount.json`'s two `qa` visits share only a 3117-character common prefix (`"Stack: ...\n\nArchitecture:\n\`\`\`..."`) out of 3628/4544 total characters — the prompts diverge exactly where NoOB's `qa` node embeds *that round's own reflect/review findings* (a JSON blob describing the specific bugs found in that revision), which legitimately differs every round by design. This is a different failure mode from spec 4.5's stated concern (growing dialog history) but produces the identical symptom: two genuine repeats of the same call type never hash equal. **Resolution: signature is shingle-set containment, not exact-hash equality.** Each node-visit's normalized core is tiled into 20-char shingles (reusing `perpetrator.extraction.text`'s own tiling approach), each shingle hashed with `xxhash` into an int for fast set operations (this is the real, load-bearing use of xxhash — not just a dict-key shortener), and two visits of the *same agent* are clustered as "the same repeating call" when `|shingles_a ∩ shingles_b| / min(|shingles_a|, |shingles_b|) > core_similarity_threshold`. Measured directly on the corpus: genuine repeats score 0.867 and 0.9 containment (`week2-run-3-wordcount.json`, `week2-fix-4-wordcount-inject.json`) and 0.867 (`week2-run-8-expense.json`); an unrelated cross-agent pair (`qa` vs `code_fixer` prompts, which don't share the architecture-recap boilerplate at all) scores 0.105. `core_similarity_threshold=0.4` sits with wide, measured margin on both sides of this split — not a knife's-edge tuning.
2. **Verdict language is capped to what a truncated trace can prove.** Every one of Corpus v1's 7 `code_fixer_loop_truncated` traces ends by hitting the 3600s pipeline ceiling *while still inside* the qa→fix cycle (manifest.json labels), never by resolving it. D1 has no signal — no such field exists on `Event` — to distinguish "the trace ended because the pipeline succeeded" from "the trace ended because it was externally truncated." (Confirmed: even `week2-run-4-tictactoe.json`, a genuine `hard_error` network failure that killed the pipeline, shows every captured `Event` at `status="ok"` — the failure happened outside any captured span.) D1's narrative therefore always states "observed repetition within the captured window," never "infinite loop" or "still looping."
3. **Threshold calibration — grounded, not guessed, and the gap is documented rather than hidden.** `Project NoOB/config.yaml` sets `max_iterations: 5` (the code's own enforced ceiling); every `positive_fix_injected`/`fix-*` trace in the corpus overrides this to `max_iterations: 2`. Grouped by node-visit (not raw event count), the maximum genuine repeat count observed **anywhere in Corpus v1, in any trace, labeled loop or not, is 2** (`week2-run-3-wordcount.json`, `week2-run-8-expense.json`). Critically, **`week2-fix-4-wordcount-inject.json` — the corpus's one legitimate, successfully-completed (`pipeline_exit_code=0`) multi-round trace — also shows exactly 2 qa node-visits**, structurally indistinguishable at the count level from the pathological cases. Resolution: **`repeat_threshold=2` (fires — matches spec's literal "N repeats" mechanism and is the only value with real positive examples), but `confidence` scales with N starting low at the threshold** (`min(0.85, 0.35 + 0.15 * (n - repeat_threshold))` → 0.35 at N=2, 0.5 at N=3, 0.65 at N=4, 0.8 at N=5). **Explicit product decision (point 3 above): shipped as-is, not gated behind a truncation-adjacency signal that the data cannot support.**
4. **Entry-path confidence excludes temporal-only chains (point 4 above).** `_root_to_node_path`'s backward walk may still traverse a temporal edge when it's the only option (the walk already prefers the highest-confidence predecessor at each step, so it only falls back to temporal when nothing stronger exists) — but the resulting confidence is computed by the shared `perpetrator.graph.path_confidence()`, which returns `None` (not 0.2) for a path that is *entirely* temporal, matching spec §3.3 exactly.

**D2 design (shallower per instruction, but two blockers found during scoping — one resolved as an architectural fix per the gate above, not left as a documented gap):**
1. **Extraction's default threshold silently drops the spec's own flagship demo scenario.** Directly measured: `sa→architect` in `week2-fix-4-wordcount-inject.json` (real `FAULT_INJECT=truncate_sa:0.25` — Architect receives exactly the first 25% of SA's output) produces a block-match fraction of **0.283**, below `extract_handoffs`'s default `text_similarity_threshold=0.5`. `match_text` returns `None` — no `Handoff`, no `LossReport`, nothing for D2 to examine. **Resolution: D2 runs its own internal `extract_handoffs(events, text_similarity_threshold=0.15)` pass**, separate from whatever `Handoff`s already exist as `data_flow` edges in the graph. This keeps Week 3's shipped default and measured precision/recall baseline (`research/week3/extraction-baseline.md`) completely untouched.
2. **`Event.status` alone gives D2 no real corpus coverage — resolved via the outcome-signal architecture (point 1 above), not documented as a permanent gap.** D2 checks `status != "ok" OR outcome == "failure"`; `outcome` is populated only when a caller applies an explicit policy (e.g. `noob_outcome_policy`) via `perpetrator.adapters`. On the real killer-demo trace, with the NoOB policy applied and a correctly-connected graph (point 4's bugfix), D2 now fires — at confidence ≈0.2, honestly reflecting a path that mixes temporal and data_flow edges. See Task 10.
3. This is compared to `week2-fix-3-todo-inject.json` (`truncate_sa:0.4`, negative control, injection technically fired but the static-web stub-QA path never reads the corrupted content) as the **negative** DoD case: D2 must not hallucinate corruption there. `noob_outcome_policy` correctly returns `None` for every event in this trace (the qa failure-report call never fires — QA passed via the stub path), so no downstream failure signal exists for D2 to (wrongly) chain to — matching the known-correct "no effect" ground truth by construction, for the *right* reason, not by accident of a missing signal.

**Tech Stack:** Adds `networkx` (Graph Builder, §4.8's stated choice) and `xxhash` (D1 signatures, §4.8's stated choice) as base dependencies. No new dev/optional extras. `perpetrator.adapters` introduces no new dependencies.

## Global Constraints

- Zero network calls in default mode (spec §4.8) — Graph Builder, adapters, and both detectors never make HTTP requests.
- No `torch`/heavy dependencies (spec §4.8).
- `Confidence` of a hypothesis chain = **minimum over the chain's graph edges** (spec §3.4), computed exclusively through the shared `perpetrator.graph.path_confidence()` helper — no detector reimplements this locally. A path consisting entirely of temporal edges yields `None` (no claim), not a low number (spec §3.3, point 4).
- `truncated_at_capture_involved` handoffs are excluded from D2's loss verdicts (spec §2, §4.2 point 4) — same discipline Extraction already applies internally.
- Every new pydantic model/field (`Evidence`, `RootCauseHypothesis`, `Event.outcome`) follows the existing `Event`/`Handoff` style: plain `BaseModel`, part of the public JSON contract (spec §3.1).
- `Event.outcome` is **never** populated by `perpetrator.ingest` or by any detector — only by an explicit, caller-invoked `apply_outcome_policy()` call. No component silently guesses a business outcome from content (point 1's core discipline).
- Framework-specific policies (`perpetrator.adapters.noob`, etc.) are documented as examples, not core mechanism — `perpetrator.adapters`'s generic `apply_outcome_policy()` is core; individual policies are not.
- Thresholds (`repeat_threshold`, `core_similarity_threshold`, `loss_threshold`, `weak_match_threshold`, Jaccard merge threshold) are configurable constructor/function parameters with named, documented defaults — never inline magic numbers.
- Detectors never mutate the `CausalGraph` they're given, and D2's internal weak-match extraction pass never touches `perpetrator.extraction`'s Week-3-measured default (`text_similarity_threshold=0.5`) — it's a separate call with an explicit lower threshold, local to D2.
- Unknown/unmatched cases are simply absent from a detector's output list — never raise (same skip-with-warning discipline as Ingest/Extraction).

---

### Task 1: Add `networkx` and `xxhash` dependencies

**Files:**
- Modify: `perpetrator/pyproject.toml`

**Interfaces:**
- Produces: `networkx` and `xxhash` importable from `perpetrator`'s venv, for all later tasks.

- [ ] **Step 1: Add the dependencies**

In `perpetrator/pyproject.toml`, change:

```toml
dependencies = [
    "pydantic>=2.0",
    "orjson>=3.10",
]
```

to:

```toml
dependencies = [
    "pydantic>=2.0",
    "orjson>=3.10",
    "networkx>=3.3",
    "xxhash>=3.4",
]
```

- [ ] **Step 2: Sync and verify**

```bash
cd perpetrator
uv sync
uv run python -c "import networkx, xxhash; print(networkx.__version__, xxhash.VERSION)"
```

Expected: prints two version strings, no `ModuleNotFoundError`.

- [ ] **Step 3: Commit**

```bash
git add perpetrator/pyproject.toml perpetrator/uv.lock
git commit -m "chore: add networkx + xxhash dependencies for Graph Builder and D1 (spec 4.8)"
```

---

### Task 2: Add `Evidence`, `RootCauseHypothesis` models and `Event.outcome` field

**Files:**
- Modify: `perpetrator/src/perpetrator/models.py`
- Test: `perpetrator/tests/test_models.py`

**Interfaces:**
- Produces: `Evidence(event_id: str, quote: str, field: str)`, `RootCauseHypothesis(chain: list[str], failure_type: str, confidence: float, narrative: str, evidence: list[Evidence], detector: str)`, and `Event.outcome: Literal["success", "failure"] | None = None` — consumed by every later task, and by Task 3's adapters and Task 9's D2 in particular.

- [ ] **Step 1: Write the failing tests**

Append to `perpetrator/tests/test_models.py`:

```python
def test_root_cause_hypothesis_roundtrips_through_json():
    from perpetrator.models import Evidence, RootCauseHypothesis

    hyp = RootCauseHypothesis(
        chain=["e1", "e2", "e3"],
        failure_type="loop",
        confidence=0.5,
        narrative="agent X repeated a call signature 2 times",
        evidence=[Evidence(event_id="e2", quote="core=...", field="inputs")],
        detector="loop",
    )
    restored = RootCauseHypothesis.model_validate_json(hyp.model_dump_json())
    assert restored == hyp


def test_event_outcome_defaults_to_none():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )
    assert e.outcome is None


def test_event_outcome_accepts_failure_and_roundtrips():
    from datetime import datetime, timezone
    from perpetrator.models import Event, EventKind, Payload

    e = Event(
        id="a", trace_id="t1", parent_id=None, agent="qa", kind=EventKind.LLM_CALL,
        t_start=datetime(2026, 1, 1, tzinfo=timezone.utc), t_end=datetime(2026, 1, 1, tzinfo=timezone.utc),
        inputs=Payload(), outputs=Payload(), tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
        outcome="failure",
    )
    restored = Event.model_validate_json(e.model_dump_json())
    assert restored.outcome == "failure"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd perpetrator
uv run pytest tests/test_models.py -k "hypothesis or outcome" -v
```

Expected: FAIL — `ImportError: cannot import name 'Evidence'` and `TypeError` (unexpected keyword `outcome`) / `AttributeError` on `.outcome`.

- [ ] **Step 3: Add the models and field**

Modify `perpetrator/src/perpetrator/models.py` — add `Literal` to the `typing` import at the top (currently only `datetime`/`StrEnum`/`BaseModel` are imported; add `from typing import Literal`), then change the `Event` class:

```python
class Event(BaseModel):
    id: str
    trace_id: str
    parent_id: str | None
    agent: str | None
    kind: EventKind
    t_start: datetime
    t_end: datetime
    inputs: Payload
    outputs: Payload
    tokens_in: int | None
    tokens_out: int | None
    tokens_unreliable: bool = False
    cost_usd: float | None
    status: str
    outcome: Literal["success", "failure"] | None = None
    attrs: dict[str, str] = {}
```

(This adds exactly one field, `outcome`, after the existing `status` field — nothing else in `Event` changes.)

Append to `perpetrator/src/perpetrator/models.py`:

```python
class Evidence(BaseModel):
    """A cited quote from a trace payload, addressed to a specific event
    (spec 3.4: "evidence обязателен... с адресами событий")."""

    event_id: str
    quote: str
    field: str


class RootCauseHypothesis(BaseModel):
    """A detector's conclusion (spec 3.4). confidence is the MIN over the
    chain's supporting evidence -- never a product -- so long chains aren't
    systematically penalized (spec 3.4's explicit rationale)."""

    chain: list[str]
    failure_type: str
    confidence: float
    narrative: str
    evidence: list[Evidence] = []
    detector: str
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/test_models.py -v
```

Expected: PASS, all tests in the file green.

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/models.py perpetrator/tests/test_models.py
git commit -m "feat: add Evidence + RootCauseHypothesis models and Event.outcome field (spec 3.1, 3.4)"
```

---

### Task 3: Outcome adapters (`perpetrator.adapters`) — resolves the D2 gate

**Files:**
- Create: `perpetrator/src/perpetrator/adapters/__init__.py`
- Create: `perpetrator/src/perpetrator/adapters/noob.py`
- Test: `perpetrator/tests/adapters/__init__.py` (empty)
- Test: `perpetrator/tests/adapters/test_apply_outcome_policy.py`
- Test: `perpetrator/tests/adapters/test_noob_policy_corpus_v1.py`

**Interfaces:**
- Consumes: `Event` from `perpetrator.models` (Task 2).
- Produces: `OutcomePolicy = Callable[[Event], str | None]`, `apply_outcome_policy(events: list[Event], policy: OutcomePolicy) -> list[Event]` (generic, in `perpetrator.adapters`), `noob_outcome_policy(event: Event) -> Literal["success", "failure"] | None` (framework-specific example, in `perpetrator.adapters.noob`). Consumed by Task 10's D2 corpus validation.

**Why this task exists — the gate (see plan's "Point 1" section above for the full resolution):** `Event.status` is `"ok"` for every event in Corpus v1, including a real QA failure and a real network failure — a generic content heuristic was considered and rejected as unreliable even on this project's own data (extraction-baseline.md's malformed-JSON case). The only honest resolution is an explicit, pluggable, non-guessing adapter layer. `noob_outcome_policy` is validated against **all 14** Corpus v1 traces before being written into detection code, not just the 2 calibration traces.

**Second gate, on this task specifically, before Task 9 (D2) starts — three things confirmed against source and code, not asserted:**

1. **What the marker actually matches, and why it isn't Extraction's fragile-JSON problem again.** `noob_outcome_policy` matches a fixed system-prompt string NoOB's own code sends (`Project NoOB/src/project_noob/agents/tester.py:66-82`, constant `INTERPRET_SYSTEM_PROMPT`, a hardcoded Python triple-quoted literal with no interpolation) -- **not** a field inside QA's own LLM-generated JSON verdict. Confirmed at `tester.py:315-330`: this exact prompt is sent only inside the `else` branch of `if passed: ... else: ...` -- a plain boolean gate in Python control flow, not a heuristic over content. Extraction's Week 3 false negative (`research/week3/extraction-baseline.md`) broke on `json.loads()` of an *LLM's own completion*, which can be malformed; this marker is never LLM output, so it cannot fail the same way. **The real fragility here is prompt-text drift across NoOB code versions, not sample-size overfitting** -- if `tester.py`'s literal changes, the marker breaks; that is a version dependency (traceable via each corpus trace's `noob_commit` in `manifest.json`), categorically different from "not enough labeled examples." Zero-FP/FN across the 14 traces is corroborating evidence, not the primary claim -- the primary claim is the `if passed: ... else: ...` gate itself. This distinction is recorded in the `noob_outcome_policy` docstring below and repeated in `research/week4/context-corruption-calibration.md` (Task 10).
2. **No auto-detection, ever -- confirmed against the canary.** `perpetrator.adapters.__init__` exports only the generic `apply_outcome_policy`; `noob_outcome_policy` lives in a separate `perpetrator.adapters.noob` submodule that must be imported explicitly. D2 (Task 9) never calls `apply_outcome_policy` itself -- it only reads whatever `outcome` a caller already set, defaulting to `None` everywhere no policy was applied. Task 10 is the only place in this plan that applies `noob_outcome_policy`, and only to NoOB corpus files. Checked the failure mode anyway: the CrewAI canary's agents (`research/week3/canary/crew_app.py:47,53`) are `role="Researcher"`/`role="Writer"`, never `"qa"` -- `noob_outcome_policy`'s first line is `if event.agent != "qa": return None`, so even a *mistaken* application would harmlessly no-op on that trace. That's a secondary safety net; the actual guard is that nothing applies any policy without an explicit, named call.
3. **`Event.outcome` is additive and backward-compatible, confirmed against the one production call site.** `outcome: Literal["success", "failure"] | None = None` (Task 2) -- checked `schema_v1.py:142-158`'s `build_event()`, the only place `Event(...)` is constructed from real trace data: it builds via keyword args and never passes `outcome=`, so it needs zero changes and gets the default. `models.py` sets no `model_config`/`extra=` restriction anywhere, so this is a plain optional-field-with-default case. `test_corpus_v1_playback.py` (Week 2) only asserts `len(result.events) > 0` per corpus file and never inspects `outcome`, so it is unaffected -- and `outcome` never comes from raw OTLP input in the first place (it's Perpetrator-computed, not part of any trace file). **Honest gap, not smoothed over:** there is no `Event`-level schema-version counter in code today to bump -- spec §5.2's "версия схемы в каждом выходе" describes the Reporter's `--json` output (Week 5, not built yet); the only versioned-schema counter that exists right now is `CausalGraph.GRAPH_SCHEMA_VERSION` (Task 5), unrelated to `Event`. This is a Week 5 Reporter concern, not invented here.

**D1's independence from this task, confirmed by inspection, not assumed:** Tasks 1, 2, 4, 5, 6, 7, 8 (dependencies, models, Graph Builder ×2, D1 signature, D1 detector, D1 corpus validation) were checked for any reference to `Event.outcome` or `perpetrator.adapters` -- none exists. Task 2 adds the `outcome` *field* to `Event` (shared plumbing every later task inherits), but `LoopDetector` never reads or writes it. D1's full path can proceed independently of this task.

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/adapters/__init__.py`: empty file.

`perpetrator/tests/adapters/test_apply_outcome_policy.py`:

```python
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload
from perpetrator.adapters import apply_outcome_policy


def _event(event_id: str, agent: str) -> Event:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent, kind=EventKind.LLM_CALL,
        t_start=t, t_end=t, inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_apply_outcome_policy_sets_outcome_from_the_given_policy():
    events = [_event("a", "qa"), _event("b", "code_fixer")]
    policy = lambda e: "failure" if e.agent == "qa" else None

    result = apply_outcome_policy(events, policy)

    assert result[0].outcome == "failure"
    assert result[1].outcome is None


def test_apply_outcome_policy_does_not_mutate_the_original_events():
    events = [_event("a", "qa")]
    apply_outcome_policy(events, lambda e: "failure")
    assert events[0].outcome is None  # original list untouched -- Event is immutable-by-convention here


def test_no_policy_applied_means_outcome_stays_none():
    events = [_event("a", "qa")]
    assert events[0].outcome is None
```

`perpetrator/tests/adapters/test_noob_policy_corpus_v1.py`:

```python
import json
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.adapters import apply_outcome_policy
from perpetrator.adapters.noob import noob_outcome_policy

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"

# Ground truth: does this trace's manifest.json entry describe a run that
# actually reached a real QA failure? Verified directly against every trace
# during design -- see the plan's "Point 1" section for the measurement.
EXPECT_FAILURE_SIGNAL = {
    "week2-fix-1-bookmarks.json": True,
    "week2-fix-2-wordcount.json": True,
    "week2-fix-3-todo-inject.json": False,  # negative control -- stub-QA never reads the corruption
    "week2-fix-4-wordcount-inject.json": True,  # the killer-demo trace
    "week2-run-1-todo.json": False,  # stub_qa_pass
    "week2-run-2-bookmarks.json": True,
    "week2-run-3-wordcount.json": True,
    "week2-run-4-tictactoe.json": False,  # hard_error -- died before QA, not a QA-content failure
    "week2-run-5-mdsite.json": True,
    "week2-run-6-urlshort.json": True,
    "week2-run-7-kanban.json": True,
    "week2-run-8-expense.json": True,
    "week2-run-9-recipe.json": False,  # stub_qa_pass
    "week2-run-10-jobqueue.json": True,
}


def test_noob_policy_matches_ground_truth_on_every_corpus_v1_trace():
    for trace_file, expect_failure in EXPECT_FAILURE_SIGNAL.items():
        result = parse_trace_file(CORPUS / trace_file)
        enriched = apply_outcome_policy(result.events, noob_outcome_policy)
        found_failure = any(e.outcome == "failure" for e in enriched)
        assert found_failure == expect_failure, f"{trace_file}: expected outcome=='failure' present={expect_failure}, got {found_failure}"


def test_noob_policy_never_returns_success():
    # this policy only knows how to recognize ONE specific failure shape --
    # it must never claim "success" (spec: outcome defaults to None, "no opinion")
    for trace_file in EXPECT_FAILURE_SIGNAL:
        result = parse_trace_file(CORPUS / trace_file)
        enriched = apply_outcome_policy(result.events, noob_outcome_policy)
        assert all(e.outcome != "success" for e in enriched)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd perpetrator
uv run pytest tests/adapters/ -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'perpetrator.adapters'`.

- [ ] **Step 3: Write the implementation**

`perpetrator/src/perpetrator/adapters/__init__.py`:

```python
from __future__ import annotations

from typing import Callable

from perpetrator.models import Event

OutcomePolicy = Callable[[Event], "str | None"]


def apply_outcome_policy(events: list[Event], policy: OutcomePolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment (spec 3.1/4.5
    amendment): populates Event.outcome from an EXPLICIT, caller-supplied
    policy. This function is core; individual policies (perpetrator.adapters.noob
    etc.) are framework-specific examples, never invoked automatically by
    Ingest or any detector -- see the Week 4 plan's "Point 1" design section
    for why a generic content heuristic was rejected."""
    return [e.model_copy(update={"outcome": policy(e)}) for e in events]


__all__ = ["OutcomePolicy", "apply_outcome_policy"]
```

`perpetrator/src/perpetrator/adapters/noob.py`:

```python
from __future__ import annotations

from typing import Literal

from perpetrator.models import Event

_QA_FAILURE_REPORT_MARKER = "DID NOT pass"


def noob_outcome_policy(event: Event) -> Literal["success", "failure"] | None:
    """Project NoOB-specific adapter (spec 4.5 amendment) -- NOT a generic
    mechanism, and not imported by perpetrator.ingest or any detector.

    This marker is NOT read from QA's own LLM-generated JSON verdict (that
    would repeat Extraction's Week 3 fragile-JSON lesson, research/week3/
    extraction-baseline.md's one false negative). It matches
    INTERPRET_SYSTEM_PROMPT, a hardcoded, non-interpolated string constant
    tester.py itself sends (Project NoOB/src/project_noob/agents/tester.py:
    66-82) -- verified at tester.py:315-330 that this exact prompt is sent
    ONLY inside the `else` branch of `if passed: ... else: ...`, a plain
    boolean gate in Python control flow, not a content heuristic. The
    zero-FP/FN result across all 14 Corpus v1 traces (see
    tests/adapters/test_noob_policy_corpus_v1.py) is corroborating evidence,
    not the primary guarantee -- the primary guarantee is this source-level
    gate. The real fragility is prompt-text drift across NoOB code versions
    (traceable via each trace's noob_commit in manifest.json), not
    corpus-sample overfitting -- see the Week 4 plan's Task 3 gate section
    for the full reasoning.

    Returns None (no opinion) for every other event -- this policy only
    recognizes ONE specific failure shape and must never claim "success"
    for anything, since a NoOB run finishing without this call could mean
    genuine success OR a failure this policy doesn't know how to recognize
    (e.g. the hard_error case)."""
    if event.agent != "qa":
        return None
    for m in event.inputs.messages:
        if m.role == "system" and _QA_FAILURE_REPORT_MARKER in m.content:
            return "failure"
    return None
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/adapters/ -v
```

Expected: PASS, all 5 tests green. (`test_noob_policy_matches_ground_truth_on_every_corpus_v1_trace` is the gate's actual proof — all 14 traces, not a cherry-picked pair.)

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/adapters/ perpetrator/tests/adapters/
git commit -m "feat: outcome adapter layer (apply_outcome_policy + noob_outcome_policy) -- resolves D2 failure-signal gate"
```

---

### Task 4: Graph Builder — `CausalGraph`, `build_graph()`, `path_confidence()`

**Files:**
- Create: `perpetrator/src/perpetrator/graph/__init__.py`
- Create: `perpetrator/src/perpetrator/graph/builder.py`
- Test: `perpetrator/tests/graph/__init__.py` (empty)
- Test: `perpetrator/tests/graph/test_builder.py`

**Interfaces:**
- Consumes: `Event`, `Handoff` from `perpetrator.models` (Task 2 and earlier).
- Produces: `CausalGraph` (dataclass: `graph: networkx.DiGraph`, `events_by_id: dict[str, Event]`), `build_graph(events: list[Event], handoffs: list[Handoff]) -> CausalGraph`, `path_confidence(graph: CausalGraph, path: list[str]) -> float | None`. Consumed by both detectors (Tasks 7, 9) and the merge layer (Task 11). Every edge in `graph.graph` carries `edge_type: str` (`"structural"|"data_flow"|"temporal"`), `confidence: float`, and `handoff: Handoff | None`.

**Note on two fixes in this task (see plan's "Point 4" section above for full detail):** (1) the temporal fallback checks the *specific* `(prev, cur)` pair (`has_edge`), not `cur`'s overall in-degree — the in-degree check was found, during Week 4 design, to silently fragment the chronological backbone whenever an unrelated `data_flow` edge happened to land on a node first. (2) `path_confidence()` is new: min-over-edges (spec 3.4), except a path consisting *entirely* of temporal edges returns `None`, never a number (spec 3.3) — this is the single shared implementation both detectors use, so the "temporal never forms a chain alone" rule is enforced in exactly one place.

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/graph/__init__.py`: empty file.

`perpetrator/tests/graph/test_builder.py`:

```python
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Handoff, LossReport, Payload
from perpetrator.graph.builder import build_graph, path_confidence


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_structural_edge_from_parent_id():
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    graph = build_graph([a, b], [])
    assert graph.graph.has_edge("a", "b")
    assert graph.graph["a"]["b"]["edge_type"] == "structural"
    assert graph.graph["a"]["b"]["confidence"] == 1.0


def test_data_flow_edge_from_handoff_takes_priority_over_temporal():
    a = _event("a", "sa", 0)
    b = _event("b", "architect", 5)
    handoff = Handoff(
        from_event_id="a", to_event_id="b", carried_content="x", mode="text",
        confidence=0.7, loss_report=LossReport(fraction_transferred=1.0),
    )
    graph = build_graph([a, b], [handoff])
    assert graph.graph["a"]["b"]["edge_type"] == "data_flow"
    assert graph.graph["a"]["b"]["confidence"] == 0.7
    assert graph.graph["a"]["b"]["handoff"] == handoff


def test_temporal_fallback_when_no_structural_or_data_flow_edge():
    a = _event("a", "ba", 0)
    b = _event("b", "sa", 5)  # no parent_id link, no handoff
    graph = build_graph([a, b], [])
    assert graph.graph["a"]["b"]["edge_type"] == "temporal"
    assert graph.graph["a"]["b"]["confidence"] == 0.2


def test_no_temporal_edge_when_that_specific_pair_already_has_an_edge():
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    graph = build_graph([a, b], [])
    # (a, b) already has a structural edge -- must not be overwritten by the temporal pass
    assert graph.graph["a"]["b"]["edge_type"] == "structural"


def test_temporal_backbone_connects_despite_unrelated_data_flow_edge():
    # Regression test for a real bug found during Week 4 design: x->c is an
    # UNRELATED data_flow edge that gives c a nonzero in-degree before the
    # temporal pass runs. The old rule ("only add temporal if cur's overall
    # in-degree is 0") would then skip connecting b->c at all, fragmenting
    # the chronological backbone. The fix checks the SPECIFIC (b, c) pair.
    x = _event("x", "unrelated_agent", -100)
    a = _event("a", "sa", 0)
    b = _event("b", "architect", 5)
    c = _event("c", "qa", 10)
    handoff = Handoff(
        from_event_id="x", to_event_id="c", carried_content="y", mode="text",
        confidence=0.6, loss_report=LossReport(fraction_transferred=1.0),
    )
    graph = build_graph([x, a, b, c], [handoff])
    assert graph.graph.has_edge("b", "c"), "b->c temporal edge must exist despite c already having an unrelated data_flow in-edge"
    assert graph.graph["b"]["c"]["edge_type"] == "temporal"


def test_events_by_id_populated():
    a = _event("a", "ba", 0)
    graph = build_graph([a], [])
    assert graph.events_by_id["a"] is a


def test_path_confidence_is_min_over_a_mixed_path():
    a = _event("a", "sa", 0)
    b = _event("b", "architect", 5, parent_id="a")  # structural, confidence 1.0
    handoff = Handoff(
        from_event_id="b", to_event_id="c", carried_content="x", mode="text",
        confidence=0.6, loss_report=LossReport(fraction_transferred=1.0),
    )
    c = _event("c", "qa", 10)
    graph = build_graph([a, b, c], [handoff])
    assert path_confidence(graph, ["a", "b", "c"]) == 0.6  # min(1.0, 0.6)


def test_path_confidence_is_none_for_a_purely_temporal_path():
    a = _event("a", "ba", 0)
    b = _event("b", "sa", 5)
    graph = build_graph([a, b], [])  # only a temporal edge connects them
    assert path_confidence(graph, ["a", "b"]) is None


def test_path_confidence_is_none_for_a_disconnected_path():
    a = _event("a", "ba", 0)
    graph = build_graph([a], [])
    assert path_confidence(graph, ["a", "nonexistent"]) is None
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd perpetrator
uv run pytest tests/graph/test_builder.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'perpetrator.graph'`.

- [ ] **Step 3: Write the implementation**

`perpetrator/src/perpetrator/graph/builder.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

from perpetrator.models import Event, Handoff

STRUCTURAL_CONFIDENCE = 1.0
TEMPORAL_CONFIDENCE = 0.2
GRAPH_SCHEMA_VERSION = 1


@dataclass
class CausalGraph:
    graph: nx.DiGraph
    events_by_id: dict[str, Event] = field(default_factory=dict)


def build_graph(events: list[Event], handoffs: list[Handoff]) -> CausalGraph:
    """list[Event] + list[Handoff] -> DiGraph (spec 4.4). Edge priority is
    structural, then data_flow, then temporal as fallback: a temporal edge
    is added for every chronologically-adjacent (prev, cur) pair in the same
    trace UNLESS that specific pair already has an edge -- checked per-pair,
    not by cur's overall in-degree (a real bug found during Week 4 design:
    an unrelated data_flow edge landing on cur first would otherwise skip
    connecting it to its true chronological predecessor, fragmenting the
    backbone -- see plan's "Point 4" section)."""
    g = nx.DiGraph()
    events_by_id = {e.id: e for e in events}
    for e in events:
        g.add_node(e.id, event=e)

    # structural: parent_id -> id
    for e in events:
        if e.parent_id is not None and e.parent_id in events_by_id:
            g.add_edge(e.parent_id, e.id, edge_type="structural", confidence=STRUCTURAL_CONFIDENCE, handoff=None)

    # data_flow: from Extraction's handoffs
    for h in handoffs:
        if h.from_event_id in events_by_id and h.to_event_id in events_by_id:
            g.add_edge(h.from_event_id, h.to_event_id, edge_type="data_flow", confidence=h.confidence, handoff=h)

    # temporal fallback: per-pair, not per-node in-degree
    by_trace: dict[str, list[Event]] = {}
    for e in events:
        by_trace.setdefault(e.trace_id, []).append(e)
    for trace_events in by_trace.values():
        ordered = sorted(trace_events, key=lambda e: e.t_start)
        for prev, cur in zip(ordered, ordered[1:]):
            if not g.has_edge(prev.id, cur.id):
                g.add_edge(prev.id, cur.id, edge_type="temporal", confidence=TEMPORAL_CONFIDENCE, handoff=None)

    return CausalGraph(graph=g, events_by_id=events_by_id)


def path_confidence(graph: CausalGraph, path: list[str]) -> float | None:
    """min-over-edges (spec 3.4) for an existing graph path -- EXCEPT a path
    consisting ENTIRELY of temporal edges asserts no causal claim at all
    (spec 3.3: temporal edges 'never form a chain by themselves') and
    returns None, not a number. A MIXED path (some temporal, some not) is a
    real, if weak, claim: the temporal hop's low confidence becomes the
    bottleneck via min(), which is spec 3.4's own mechanism for surfacing
    the weakest link -- not a special case. Both LoopDetector (D1) and
    ContextCorruptionDetector (D2) use this single implementation so the
    rule is enforced in exactly one place."""
    if len(path) < 2:
        return None
    edge_types: list[str] = []
    confidences: list[float] = []
    for u, v in zip(path, path[1:]):
        edge = graph.graph.get_edge_data(u, v)
        if edge is None:
            return None
        edge_types.append(edge["edge_type"])
        confidences.append(edge["confidence"])
    if all(t == "temporal" for t in edge_types):
        return None
    return min(confidences)
```

`perpetrator/src/perpetrator/graph/__init__.py`:

```python
from __future__ import annotations

from perpetrator.graph.builder import CausalGraph, build_graph, path_confidence

__all__ = ["CausalGraph", "build_graph", "path_confidence"]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/graph/ -v
```

Expected: PASS, all 9 tests green.

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/graph/ perpetrator/tests/graph/
git commit -m "feat: Graph Builder -- CausalGraph, build_graph, path_confidence (spec 4.4, 3.3, 3.4)"
```

---

### Task 5: `CausalGraph` serialization (JSON + GraphML)

**Files:**
- Modify: `perpetrator/src/perpetrator/graph/builder.py`
- Test: `perpetrator/tests/graph/test_serialization.py`

**Interfaces:**
- Produces: `CausalGraph.to_json() -> dict`, `CausalGraph.to_graphml(path: Path) -> None`. Satisfies spec §4.4 "Сериализация: JSON (версионированная схема) и GraphML" and contributes to Week 4's DoD ("граф сериализуется").

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/graph/test_serialization.py`:

```python
from datetime import datetime, timedelta, timezone
from pathlib import Path

from perpetrator.models import Event, EventKind, Payload
from perpetrator.graph.builder import build_graph, GRAPH_SCHEMA_VERSION


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_to_json_has_versioned_schema_and_round_trips_structure():
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    graph = build_graph([a, b], [])

    data = graph.to_json()

    assert data["schema_version"] == GRAPH_SCHEMA_VERSION
    assert {n["id"] for n in data["nodes"]} == {"a", "b"}
    assert len(data["edges"]) == 1
    edge = data["edges"][0]
    assert edge["from"] == "a" and edge["to"] == "b"
    assert edge["edge_type"] == "structural"
    assert edge["confidence"] == 1.0


def test_to_graphml_writes_a_file(tmp_path: Path):
    a = _event("a", "ba", 0)
    b = _event("b", "sa", 5, parent_id="a")
    graph = build_graph([a, b], [])

    out = tmp_path / "graph.graphml"
    graph.to_graphml(out)

    assert out.exists()
    assert out.read_text(encoding="utf-8").startswith("<?xml")
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/graph/test_serialization.py -v
```

Expected: FAIL with `AttributeError: 'CausalGraph' object has no attribute 'to_json'`.

- [ ] **Step 3: Implement serialization**

Add these two methods to the `CausalGraph` dataclass body in `perpetrator/src/perpetrator/graph/builder.py` (dataclasses support methods; `GRAPH_SCHEMA_VERSION` and `Path` are already defined/imported from Task 4):

```python
@dataclass
class CausalGraph:
    graph: nx.DiGraph
    events_by_id: dict[str, Event] = field(default_factory=dict)

    def to_json(self) -> dict:
        """Versioned JSON schema (spec 3.1, 4.4) -- nodes carry the full
        Event as its own pydantic JSON shape, edges carry type/confidence
        (the Handoff object itself is not duplicated here -- callers needing
        it use events_by_id plus the from/to ids to look up Extraction's
        original output)."""
        nodes = [
            {"id": node_id, "event": self.graph.nodes[node_id]["event"].model_dump(mode="json")}
            for node_id in self.graph.nodes
        ]
        edges = [
            {
                "from": u,
                "to": v,
                "edge_type": data["edge_type"],
                "confidence": data["confidence"],
            }
            for u, v, data in self.graph.edges(data=True)
        ]
        return {"schema_version": GRAPH_SCHEMA_VERSION, "nodes": nodes, "edges": edges}

    def to_graphml(self, path: Path) -> None:
        """GraphML export (spec 4.4) -- networkx can't serialize arbitrary
        objects as attributes, so node/edge attrs are reduced to primitives
        first (a copy, the original graph is untouched)."""
        export = nx.DiGraph()
        for node_id, data in self.graph.nodes(data=True):
            event = data["event"]
            export.add_node(node_id, agent=event.agent or "", kind=str(event.kind), status=event.status)
        for u, v, data in self.graph.edges(data=True):
            export.add_edge(u, v, edge_type=data["edge_type"], confidence=data["confidence"])
        nx.write_graphml(export, path)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/graph/ -v
```

Expected: PASS, all tests green (Task 4's 9 + Task 5's 2).

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/graph/builder.py perpetrator/tests/graph/test_serialization.py
git commit -m "feat: CausalGraph JSON + GraphML serialization (spec 4.4)"
```

---

### Task 6: D1 signature construction (shingle containment) + node-visit clustering

**Files:**
- Create: `perpetrator/src/perpetrator/detectors/__init__.py`
- Create: `perpetrator/src/perpetrator/detectors/base.py`
- Create: `perpetrator/src/perpetrator/detectors/loop.py`
- Test: `perpetrator/tests/detectors/__init__.py` (empty)
- Test: `perpetrator/tests/detectors/test_loop_signature.py`

**Interfaces:**
- Consumes: `Event` from `perpetrator.models`.
- Produces: `_normalized_core(event: Event) -> str`, `_shingles(text: str, size: int) -> set[str]`, `_hashed_shingles(event: Event, shingle_size: int) -> frozenset[int]`, `NodeVisit` (dataclass: `representative: Event`, `events: list[Event]`, `core_shingles: frozenset[int]`), `_group_node_visits(events: list[Event], shingle_size: int) -> list[NodeVisit]`, `_core_similarity(a: frozenset[int], b: frozenset[int]) -> float`, `_cluster_node_visits(visits: list[NodeVisit], core_similarity_threshold: float) -> list[list[NodeVisit]]` — all in `perpetrator.detectors.loop`, consumed by Task 7's `LoopDetector`. Also defines the `Detector` Protocol in `perpetrator.detectors.base`, consumed by Task 7 and Task 9.

**Note on the design change from a first draft:** an exact-hash version of this task (hash the verbatim normalized core, group by hash equality) was checked against the two corpus traces with a genuine repeat *before* being written here, per the controller's "проверяем сразу" instruction, and failed: `week2-run-3-wordcount.json`'s two `qa` visits share a 3117-char common prefix out of 3628/4544 total chars, diverging exactly where NoOB's `qa` node embeds that round's own reflect-findings JSON (content that legitimately differs every round). Two real repeats of the same call never hash equal verbatim. This task implements the corrected, measured design directly — see the plan's design section for the full numbers (containment 0.867-0.9 for genuine repeats, 0.105 for an unrelated cross-agent pair).

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/detectors/__init__.py`: empty file.

`perpetrator/tests/detectors/test_loop_signature.py`:

```python
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.detectors.loop import (
    _cluster_node_visits,
    _core_similarity,
    _group_node_visits,
    _hashed_shingles,
    _normalized_core,
    _shingles,
)


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None, user_msg: str = "") -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    messages = [PayloadMessage(role="user", content=user_msg)] if user_msg else []
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=messages), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_normalized_core_uses_agent_kind_and_last_user_message():
    e = _event("a", "qa", 0, user_msg="run the tests")
    core = _normalized_core(e)
    assert "qa" in core
    assert "run the tests" in core


def test_shingles_tiles_text_into_fixed_size_windows():
    s = _shingles("A" * 25, size=20)
    assert len(s) == 6  # 25 - 20 + 1 sliding windows


def test_shingles_of_short_text_returns_whole_text_as_one_shingle():
    s = _shingles("short", size=20)
    assert s == {"short"}


def test_core_similarity_is_containment_over_smaller_set():
    a = _hashed_shingles(_event("a", "qa", 0, user_msg="X" * 100))
    # b shares a's content as a prefix, plus 500 extra unique chars appended
    b = _hashed_shingles(_event("b", "qa", 100, user_msg="X" * 100 + "Y" * 500))
    similarity = _core_similarity(a, b)
    assert similarity > 0.9  # nearly all of a's (smaller) shingles are found in b


def test_core_similarity_is_low_for_unrelated_text():
    a = _hashed_shingles(_event("a", "qa", 0, user_msg="X" * 100))
    b = _hashed_shingles(_event("b", "code_fixer", 0, user_msg="Z" * 100))
    assert _core_similarity(a, b) < 0.1


def test_group_node_visits_collapses_events_sharing_a_parent_id():
    # simulates NoOB's qa_node internal ReAct scaffold: 3 raw Events, one parent span
    e1 = _event("s1", "qa", 0, parent_id="qa-visit-1", user_msg="ctx")
    e2 = _event("s2", "qa", 5, parent_id="qa-visit-1", user_msg="ctx")
    e3 = _event("s3", "qa", 10, parent_id="qa-visit-1", user_msg="ctx")
    visits = _group_node_visits([e1, e2, e3])
    assert len(visits) == 1
    assert visits[0].representative.id == "s1"  # earliest by t_start
    assert len(visits[0].events) == 3


def test_group_node_visits_keeps_separate_parent_ids_as_separate_visits():
    e1 = _event("s1", "qa", 0, parent_id="qa-visit-1", user_msg="ctx")
    e2 = _event("s2", "qa", 100, parent_id="qa-visit-2", user_msg="ctx")
    visits = _group_node_visits([e1, e2])
    assert len(visits) == 2


def test_group_node_visits_treats_events_without_parent_id_as_their_own_visit():
    e1 = _event("s1", "ba", 0)
    visits = _group_node_visits([e1])
    assert len(visits) == 1
    assert visits[0].representative.id == "s1"


def test_cluster_node_visits_groups_same_agent_similar_core_and_separates_others():
    stable_prefix = "Stack: python\n\nArchitecture:\n" + ("X" * 200)
    v1 = _group_node_visits([_event("a", "qa", 0, user_msg=stable_prefix + "round1 findings")])[0]
    v2 = _group_node_visits([_event("b", "qa", 300, user_msg=stable_prefix + "round2 different findings entirely")])[0]
    v3 = _group_node_visits([_event("c", "code_fixer", 150, user_msg="fix the bug in main.py")])[0]

    clusters = _cluster_node_visits([v1, v2, v3], core_similarity_threshold=0.4)

    qa_cluster = next(c for c in clusters if len(c) == 2)
    assert {v.representative.id for v in qa_cluster} == {"a", "b"}
    assert any(len(c) == 1 and c[0].representative.id == "c" for c in clusters)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/detectors/test_loop_signature.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'perpetrator.detectors'`.

- [ ] **Step 3: Write the implementation**

`perpetrator/src/perpetrator/detectors/base.py`:

```python
from __future__ import annotations

from typing import Protocol

from perpetrator.graph import CausalGraph
from perpetrator.models import RootCauseHypothesis


class Detector(Protocol):
    """Plugin interface (spec 4.5) -- third-party detectors register via
    entry points as separate pip packages; this Protocol is the contract."""

    name: str

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]: ...
```

`perpetrator/src/perpetrator/detectors/loop.py`:

```python
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import networkx as nx
import xxhash

from perpetrator.models import Event

DEFAULT_SHINGLE_SIZE = 20


def _normalized_core(event: Event) -> str:
    """Semantic call signature core (spec 4.5): tool name + args if present,
    else the last user message. NoOB's schema_v1 never populates
    EventKind.TOOL_CALL (verified: every ingested event is llm_call), so for
    this corpus the core is always the last user message; the tool-name+args
    branch is left in place for frameworks/ingest rows that do populate
    tool_call events."""
    last_user = next(
        (m.content for m in reversed(event.inputs.messages) if m.role in ("user", "human", "tool")),
        "",
    )
    return f"{event.agent or ''}|{event.kind}|{last_user}"


def _shingles(text: str, size: int = DEFAULT_SHINGLE_SIZE) -> set[str]:
    if len(text) < size:
        return {text} if text else set()
    return {text[i : i + size] for i in range(len(text) - size + 1)}


def _hashed_shingles(event: Event, shingle_size: int = DEFAULT_SHINGLE_SIZE) -> frozenset[int]:
    core = _normalized_core(event)
    return frozenset(xxhash.xxh64_intdigest(s) for s in _shingles(core, shingle_size))


def _core_similarity(a: frozenset[int], b: frozenset[int]) -> float:
    """Containment over the SMALLER set, not Jaccard -- deliberately robust
    to one visit's core being much longer than the other's (e.g. NoOB's qa
    prompt grows with accumulated file listings across a run), which is
    exactly the shape measured on real repeats: 0.867-0.9 containment vs
    0.105 for an unrelated cross-agent pair (see plan's design section for
    the full measurement)."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


@dataclass
class NodeVisit:
    """One logical step in the pipeline -- a group of raw Events sharing a
    parent_id (verified against Corpus v1: NoOB's OTel span nesting puts one
    parent span per LangGraph node execution, so a node's internal
    multi-turn tool-use scaffold produces several sibling Events under one
    parent, not several independent 'iterations'). Clustering per raw
    Event would count that internal scaffold as repeated-signature noise;
    grouping first is what makes the loop signal mean what spec 4.5 says it
    means."""

    representative: Event
    events: list[Event]
    core_shingles: frozenset[int]


def _group_node_visits(events: list[Event], shingle_size: int = DEFAULT_SHINGLE_SIZE) -> list[NodeVisit]:
    groups: dict[str, list[Event]] = defaultdict(list)
    order: list[str] = []
    for e in events:
        key = e.parent_id if e.parent_id is not None else f"__no_parent__{e.id}"
        if key not in groups:
            order.append(key)
        groups[key].append(e)

    visits = []
    for key in order:
        members = sorted(groups[key], key=lambda e: e.t_start)
        representative = members[0]
        visits.append(NodeVisit(
            representative=representative,
            events=members,
            core_shingles=_hashed_shingles(representative, shingle_size),
        ))
    return visits


def _cluster_node_visits(visits: list[NodeVisit], core_similarity_threshold: float) -> list[list[NodeVisit]]:
    """Groups node-visits into 'same repeating call' clusters: same agent AND
    same kind (cheap partition, avoids ever comparing unrelated agents'
    content) AND core_similarity above threshold within that partition
    (networkx connected-components over a similarity graph -- reuses the
    dependency already added for Graph Builder in Task 1)."""
    by_agent_kind: dict[tuple[str | None, str], list[NodeVisit]] = defaultdict(list)
    for v in visits:
        by_agent_kind[(v.representative.agent, v.representative.kind)].append(v)

    clusters: list[list[NodeVisit]] = []
    for group in by_agent_kind.values():
        g = nx.Graph()
        by_id = {v.representative.id: v for v in group}
        g.add_nodes_from(by_id.keys())
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                if _core_similarity(a.core_shingles, b.core_shingles) > core_similarity_threshold:
                    g.add_edge(a.representative.id, b.representative.id)
        for component in nx.connected_components(g):
            clusters.append([by_id[node_id] for node_id in component])
    return clusters
```

`perpetrator/src/perpetrator/detectors/__init__.py`:

```python
from __future__ import annotations

from perpetrator.detectors.base import Detector

__all__ = ["Detector"]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/detectors/test_loop_signature.py -v
```

Expected: PASS, all 9 tests green.

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/detectors/
git commit -m "feat: D1 shingle-containment signature + node-visit clustering (spec 4.5)"
```

---

### Task 7: `LoopDetector` (D1) full implementation

**Files:**
- Modify: `perpetrator/src/perpetrator/detectors/loop.py`
- Modify: `perpetrator/src/perpetrator/detectors/__init__.py`
- Test: `perpetrator/tests/detectors/test_loop.py`

**Interfaces:**
- Consumes: `CausalGraph`, `path_confidence` (Task 4), `NodeVisit`/`_group_node_visits`/`_cluster_node_visits`/`_normalized_core` (Task 6), `RootCauseHypothesis`/`Evidence` (Task 2).
- Produces: `LoopDetector` class implementing `Detector` (Task 6's protocol) — `LoopDetector(repeat_threshold: int = 2, core_similarity_threshold: float = 0.4).detect(graph: CausalGraph) -> list[RootCauseHypothesis]`. Consumed by Task 11 (merge layer) and Task 12 (integration test).

**Point 3's product decision, applied here:** fires at `repeat_threshold=2` with confidence capped at ≤0.4 there, deliberately — not gated behind a truncation-adjacency signal that `Event` cannot provide. See the plan's "Point 3" section for the full reasoning.

**Point 4's fix, applied here:** entry-path confidence now goes through the shared `perpetrator.graph.path_confidence()` (Task 4) instead of a locally-duplicated `_chain_edge_confidence` — a purely-temporal entry path now correctly contributes `None` (no claim), not 0.2.

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/detectors/test_loop.py`:

```python
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.loop import LoopDetector


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None, user_msg: str = "") -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    messages = [PayloadMessage(role="user", content=user_msg)] if user_msg else []
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=messages), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_no_hypothesis_below_repeat_threshold():
    events = [_event("a", "qa", 0, user_msg="verdict?")]
    graph = build_graph(events, [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []


def test_fires_at_default_threshold_with_low_confidence():
    # two qa visits, same core -- the minimum that can fire (spec's own literal N-repeats mechanism).
    # a and b are connected only by a temporal edge, but that edge is NOT part of the
    # entry path (a is the first occurrence, has no predecessors at all) -- confidence
    # here comes entirely from the repeat-count formula, not graph edges.
    a = _event("a", "qa", 0, user_msg="verdict?")
    b = _event("b", "qa", 300, user_msg="verdict?")
    graph = build_graph([a, b], [])
    hyps = LoopDetector().detect(graph)
    assert len(hyps) == 1
    assert hyps[0].failure_type == "loop"
    assert hyps[0].detector == "loop"
    assert 0.3 <= hyps[0].confidence <= 0.4
    assert "observed repetition" in hyps[0].narrative.lower() or "not confirmation" in hyps[0].narrative.lower()
    assert "a" in hyps[0].chain and "b" in hyps[0].chain


def test_confidence_increases_with_more_repeats():
    events = [_event(f"e{i}", "qa", i * 300, user_msg="verdict?") for i in range(4)]
    graph = build_graph(events, [])
    hyps = LoopDetector().detect(graph)
    assert len(hyps) == 1
    assert hyps[0].confidence > 0.5


def test_does_not_conflate_react_subturns_within_one_node_visit_as_repeats():
    # 3 raw Events, one parent (one qa node-visit's internal tool-use scaffold) -- must NOT fire
    sub1 = _event("s1", "qa", 0, parent_id="visit-1", user_msg="ctx")
    sub2 = _event("s2", "qa", 5, parent_id="visit-1", user_msg="ctx")
    sub3 = _event("s3", "qa", 10, parent_id="visit-1", user_msg="ctx")
    graph = build_graph([sub1, sub2, sub3], [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []


def test_different_agents_with_different_signatures_do_not_merge():
    qa = _event("a", "qa", 0, user_msg="verdict?")
    fixer = _event("b", "code_fixer", 300, user_msg="fix it")
    graph = build_graph([qa, fixer], [])
    hyps = LoopDetector().detect(graph)
    assert hyps == []


def test_entry_path_confidence_is_none_when_ancestry_is_purely_temporal():
    # root -> a is a purely temporal edge (root and a share no structural/data_flow
    # link); a and b then repeat. Confidence must come from the repeat-count formula
    # alone (entry_confidence is None), not from the temporal 0.2 (spec 3.3).
    root = _event("root", "ba", 0, user_msg="kickoff")
    a = _event("a", "qa", 300, user_msg="verdict?")
    b = _event("b", "qa", 600, user_msg="verdict?")
    graph = build_graph([root, a, b], [])
    hyps = LoopDetector().detect(graph)
    assert len(hyps) == 1
    assert 0.3 <= hyps[0].confidence <= 0.4  # unaffected by the purely-temporal root->a edge
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
uv run pytest tests/detectors/test_loop.py -v
```

Expected: FAIL with `ImportError: cannot import name 'LoopDetector'`.

- [ ] **Step 3: Implement `LoopDetector`**

Append to `perpetrator/src/perpetrator/detectors/loop.py`:

```python
from perpetrator.graph import CausalGraph, path_confidence
from perpetrator.models import Evidence, RootCauseHypothesis

DEFAULT_REPEAT_THRESHOLD = 2
DEFAULT_CORE_SIMILARITY_THRESHOLD = 0.4
MAX_LOOP_CONFIDENCE = 0.85
CONFIDENCE_STEP = 0.15
BASE_CONFIDENCE = 0.35


def _root_to_node_path(graph: CausalGraph, node_id: str) -> list[str]:
    """Walk backward from node_id via the highest-confidence incoming edge
    at each step, to a root with no predecessors -- the causal ancestry
    spec 4.5 calls the loop's 'точка входа' (entry point). May traverse a
    temporal edge when it's the only option (the max()-confidence choice
    naturally prefers non-temporal edges when available); path_confidence()
    is what actually enforces spec 3.3's rule on the result, not this walk."""
    path = [node_id]
    seen = {node_id}
    current = node_id
    while True:
        preds = list(graph.graph.predecessors(current))
        if not preds:
            break
        best = max(preds, key=lambda p: graph.graph[p][current]["confidence"])
        if best in seen:
            break
        path.append(best)
        seen.add(best)
        current = best
    return list(reversed(path))


class LoopDetector:
    """D1 (spec 4.5): a repeating call signature across node-visits, not a
    cycle in the graph (the graph is a DAG by construction). Repeats are
    found by shingle-containment clustering (Task 6), not exact-hash
    equality -- verified necessary against real corpus data. Fires at
    repeat_threshold=2 -- the minimum value with any real positive example
    in Corpus v1 -- but confidence starts low there and only rises with N,
    because N=2 is also exactly what the corpus's one legitimate
    successfully-completed multi-round trace shows. This is an explicit
    product decision (plan's "Point 3"), not an unresolved test detail: a
    truncation-adjacency requirement was considered and rejected because
    Event carries no field that could support it."""

    name = "loop"

    def __init__(self, repeat_threshold: int = DEFAULT_REPEAT_THRESHOLD, core_similarity_threshold: float = DEFAULT_CORE_SIMILARITY_THRESHOLD):
        self.repeat_threshold = repeat_threshold
        self.core_similarity_threshold = core_similarity_threshold

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]:
        events = [data["event"] for _, data in graph.graph.nodes(data=True)]
        events.sort(key=lambda e: e.t_start)
        visits = _group_node_visits(events)
        clusters = _cluster_node_visits(visits, self.core_similarity_threshold)

        hypotheses: list[RootCauseHypothesis] = []
        for group in clusters:
            n = len(group)
            if n < self.repeat_threshold:
                continue
            group.sort(key=lambda v: v.representative.t_start)
            agent = group[0].representative.agent or "unknown"

            entry_path = _root_to_node_path(graph, group[0].representative.id)
            entry_confidence = path_confidence(graph, entry_path)
            repeat_confidence = min(MAX_LOOP_CONFIDENCE, BASE_CONFIDENCE + CONFIDENCE_STEP * (n - self.repeat_threshold))
            confidence = min(entry_confidence, repeat_confidence) if entry_confidence is not None else repeat_confidence

            chain = entry_path + [v.representative.id for v in group[1:]]
            evidence = [
                Evidence(event_id=v.representative.id, quote=_normalized_core(v.representative)[:300], field="inputs")
                for v in group
            ]
            narrative = (
                f"Agent '{agent}' repeated the same call signature {n} times between "
                f"{group[0].representative.t_start.isoformat()} and {group[-1].representative.t_start.isoformat()}. "
                "This is an observed repetition within the captured trace window -- not confirmation of an "
                "unbounded loop. Event data alone cannot distinguish a pattern that resolved outside this "
                "capture from one that was externally truncated mid-cycle."
            )
            hypotheses.append(RootCauseHypothesis(
                chain=chain,
                failure_type="loop",
                confidence=confidence,
                narrative=narrative,
                evidence=evidence,
                detector=self.name,
            ))
        return hypotheses
```

Update `perpetrator/src/perpetrator/detectors/__init__.py`:

```python
from __future__ import annotations

from perpetrator.detectors.base import Detector
from perpetrator.detectors.loop import LoopDetector

__all__ = ["Detector", "LoopDetector"]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/detectors/test_loop.py -v
```

Expected: PASS, all 7 tests green.

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/detectors/
git commit -m "feat: implement LoopDetector (D1, spec 4.5) using shared path_confidence"
```

---

### Task 8: D1 validated against Corpus v1 + threshold calibration findings doc

**Files:**
- Test: `perpetrator/tests/detectors/test_loop_corpus_v1.py`
- Create: `research/week4/loop-threshold-calibration.md`

**Interfaces:**
- Consumes: `parse_trace_file` (Ingest, existing), `extract_handoffs` (Extraction, existing), `build_graph` (Task 4), `LoopDetector` (Task 7).
- Produces: no new code — this is the corpus-level proof that Task 7's `LoopDetector` behaves exactly as the design section predicted, plus the write-up the controller asked to have "explicitly fixed in findings."

- [ ] **Step 1: Write the corpus test**

`perpetrator/tests/detectors/test_loop_corpus_v1.py`:

```python
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.loop import LoopDetector

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"

# Grouped by node-visit (parent_id) and clustered by shingle containment,
# these 3 Corpus v1 traces show a genuine 2x repeat of a node's call
# signature -- measured directly (see research/week4/loop-threshold-calibration.md):
#   week2-run-3-wordcount.json:  qa repeats (containment 0.867), code_fixer repeats too
#   week2-run-8-expense.json:    qa repeats (containment 0.867), code_fixer repeats too
#   week2-run-7-kanban.json:     qa repeats (containment 0.922); code_fixer visited only
#                                 once (truncated before a 2nd fix attempt) -- the qa
#                                 repeat alone is enough to cross repeat_threshold=2
REPEAT_TRACES = ["week2-run-3-wordcount.json", "week2-run-8-expense.json", "week2-run-7-kanban.json"]

# The other 4 code_fixer_loop_truncated-labeled traces show only a single
# qa visit and a single code_fixer visit -- no repeated signature to find at
# all (verified: every agent's node-visit count is 1 in each of these).
# LoopDetector correctly does not fire on these; that is not a miss.
SINGLE_ENTRY_LOOP_LABELED_TRACES = [
    "week2-run-2-bookmarks.json", "week2-run-5-mdsite.json",
    "week2-run-6-urlshort.json", "week2-run-10-jobqueue.json",
]

# The corpus's one legitimate, successfully-completed multi-round trace
# (max_iterations=2 config override, pipeline_exit_code=0). Structurally
# identical at N=2 (qa containment 0.9) to the true pathological cases --
# LoopDetector WILL fire here too, but at the lowest confidence band, by
# EXPLICIT product decision (plan's "Point 3"), not by accident.
LEGITIMATE_FORCED_COMPLETION_TRACE = "week2-fix-4-wordcount-inject.json"


def _detect(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    handoffs = extract_handoffs(result.events)
    graph = build_graph(result.events, handoffs)
    return LoopDetector().detect(graph)


def test_fires_on_traces_with_a_genuine_two_round_repeat():
    for trace_file in REPEAT_TRACES:
        hyps = _detect(trace_file)
        assert hyps, f"expected a loop hypothesis on {trace_file}"


def test_does_not_fire_on_single_entry_loop_labeled_traces():
    for trace_file in SINGLE_ENTRY_LOOP_LABELED_TRACES:
        hyps = _detect(trace_file)
        assert hyps == [], (
            f"{trace_file} only shows a single node-visit per agent (verified during design) -- "
            "a hit here would mean the node-visit grouping or clustering regressed"
        )


def test_fires_at_low_confidence_on_the_legitimate_forced_completion_trace():
    hyps = _detect(LEGITIMATE_FORCED_COMPLETION_TRACE)
    assert hyps, "expected the known N=2 hit on the forced-completion trace (explicit product decision, plan's Point 3)"
    assert all(h.confidence <= 0.4 for h in hyps), (
        "the forced-completion trace must land in the lowest confidence band -- "
        "this is the documented threshold-calibration limitation, not a bug"
    )
```

- [ ] **Step 2: Run the test**

```bash
cd perpetrator
uv run pytest tests/detectors/test_loop_corpus_v1.py -v
```

Expected: PASS, all 3 tests green. (These assertions were derived from direct measurement during design, not guessed — if any fails, re-check the node-visit grouping against the specific trace before adjusting the test.)

- [ ] **Step 3: Write the calibration findings doc**

`research/week4/loop-threshold-calibration.md`:

```markdown
# D1 LoopDetector threshold calibration (Week 4)

## What's being calibrated

`repeat_threshold` (default 2) and the confidence formula
`min(0.85, 0.35 + 0.15 * (n - repeat_threshold))`, per spec 4.5's "N
повторов сигнатуры за окно T" mechanism.

## The numbers this is grounded in

- `Project NoOB/config.yaml`: `max_iterations: 5` -- the code's own enforced
  ceiling on qa<->code_fixer rounds.
- Every `fix-*`/`positive_fix_injected` trace in Corpus v1 overrides this to
  `max_iterations: 2` (see `research/week2/corpus/manifest.json`).
- Grouped by node-visit (`Event.parent_id`, not raw `Event` count -- raw
  count is inflated by NoOB's internal ReAct tool-use scaffolds), the
  maximum repeat count observed **in any Corpus v1 trace, labeled loop or
  not**, is 2:
  - `week2-run-3-wordcount.json`: qa=2, code_fixer=2 (genuine repeat)
  - `week2-run-8-expense.json`: qa=2, code_fixer=2 (genuine repeat)
  - `week2-run-7-kanban.json`: qa=2, code_fixer=1 (partial -- entered qa a
    second time, but truncated before code_fixer could run again)
  - all other `code_fixer_loop_truncated`-labeled traces: qa=1, code_fixer=1
    (single entry, truncated before any repetition was possible)
  - `week2-fix-4-wordcount-inject.json` (the corpus's one legitimate,
    successfully-completed multi-round trace, `pipeline_exit_code=0`):
    qa=2, code_fixer=1

## The limitation, stated plainly

**`repeat_threshold=2` is the only value with any real positive example in
Corpus v1, and it is simultaneously satisfied by the corpus's one known
*legitimate* multi-round trace.** Node-visit-level repeat count alone
cannot separate "genuinely stuck in a cycle" from "healthy iterative fix,
happened to need exactly 2 rounds" at N=2, because Corpus v1 contains
exactly one example of the latter and no example of anything past N=2 in
either category.

## Product decision (not a workaround)

Considered and rejected: gating N=2 hits behind a "trace was truncated near
the repeat" corroborating signal. `Event` has no field that distinguishes
"this trace ended because the pipeline succeeded" from "this trace ended
because it was externally truncated" (confirmed even on
`week2-run-4-tictactoe.json`'s genuine `hard_error`). Implementing that gate
would suppress every N=2 hit, including the two genuinely pathological ones.

Shipped instead: confidence capped at ≤0.4 at N=2, rising only past what's
ever been legitimately observed. This is spec 3.4's own philosophy --
"hypothesis + confidence + evidence," never bare "cause" -- applied
honestly to a case where the detector genuinely cannot yet tell two
situations apart. If Corpus v2 (Week 5, 30+ traces) adds a labeled example
of a genuine 3+-round loop or a legitimate 3+-round healthy fix,
`repeat_threshold` and the confidence formula should be re-measured against
it -- this document should be updated, not silently superseded.

## What D1 does NOT claim

Every trace here ends by hitting NoOB's pipeline timeout (or, in the
forced-completion case, `max_iterations`) -- never by D1 observing the
pattern resolve. `Event` carries no field that distinguishes "the run
succeeded after this" from "the run was cut off here." D1's narrative
always says "observed repetition within the captured window," never
"infinite loop."
```

- [ ] **Step 4: Commit**

```bash
git add perpetrator/tests/detectors/test_loop_corpus_v1.py research/week4/loop-threshold-calibration.md
git commit -m "test: validate LoopDetector against Corpus v1, document threshold calibration limits"
```

---

### Task 9: D2 `ContextCorruptionDetector` implementation (gate resolved — outcome signal wired in)

**Files:**
- Create: `perpetrator/src/perpetrator/detectors/context_corruption.py`
- Modify: `perpetrator/src/perpetrator/detectors/__init__.py`
- Test: `perpetrator/tests/detectors/test_context_corruption.py`

**Interfaces:**
- Consumes: `CausalGraph`, `path_confidence` (Task 4), `extract_handoffs` (Extraction, existing, called internally with a lowered threshold), `RootCauseHypothesis`/`Evidence` (Task 2). Reads `Event.status`/`Event.outcome` (Task 2) — never populates `outcome` itself (that's the caller's job, via `perpetrator.adapters`, Task 3).
- Produces: `ContextCorruptionDetector` implementing `Detector` — `ContextCorruptionDetector(loss_threshold: float = 0.5, weak_match_threshold: float = 0.15).detect(graph: CausalGraph) -> list[RootCauseHypothesis]`. Consumed by Task 10 and Task 12.

**This task was gated on Point 1's resolution (see plan's design section) — now in place:** the "downstream failure" check is `status != "ok" OR outcome == "failure"`. D2 never computes `outcome` — it only reads whatever a caller already populated via `apply_outcome_policy`. **Point 4's fix also applies here:** the corruption→failure path's confidence goes through `path_confidence()`, so a path connecting the two *only* via temporal edges does not fire (no claim), while a *mixed* path (some temporal, some real edges) fires at the honestly-computed minimum.

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/detectors/test_context_corruption.py`:

```python
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.context_corruption import ContextCorruptionDetector


def _event(event_id: str, agent: str, offset: int, status: str = "ok", outcome: str | None = None,
           parent_id: str | None = None, out_text: str = "", in_text: str = "") -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    outputs = Payload(messages=[PayloadMessage(role="assistant", content=out_text)]) if out_text else Payload()
    inputs = Payload(messages=[PayloadMessage(role="user", content=in_text)]) if in_text else Payload()
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=inputs, outputs=outputs,
        tokens_in=None, tokens_out=None, cost_usd=None, status=status, outcome=outcome,
    )


def test_no_hypothesis_when_no_downstream_failure():
    # severe loss, but nothing downstream ever fails (no status error, no outcome=="failure") -- must NOT fire
    # (this mirrors week2-fix-3-todo-inject.json's negative-control shape)
    full_output = "A" * 200
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50])  # only 25% survived
    graph = build_graph([a, b], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert hyps == []


def test_fires_when_severe_loss_reaches_a_downstream_status_failure():
    # this is the shape Extraction's default threshold would MISS entirely
    # (measured directly on week2-fix-4-wordcount-inject.json: 28% block match,
    # below the default 0.5 similarity_threshold, so no Handoff is produced at
    # all with the default -- D2's internal weak-match pass is what finds it)
    full_output = "A" * 200
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert len(hyps) == 1
    assert hyps[0].failure_type == "context_corruption"
    assert hyps[0].detector == "context_corruption"
    assert "a" in hyps[0].chain and "c" in hyps[0].chain


def test_fires_via_outcome_signal_when_status_is_ok():
    # the business-level failure signal (Point 1's resolution) -- status stays
    # "ok" (the LLM call itself succeeded), but outcome=="failure" (a caller
    # already applied an outcome policy) is enough on its own
    full_output = "A" * 200
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="ok", outcome="failure", parent_id="b")
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert len(hyps) == 1
    assert "c" in hyps[0].chain


def test_does_not_fire_when_only_a_purely_temporal_path_connects_source_to_failure():
    # a and c are far apart with nothing connecting them but the temporal
    # backbone (no parent_id, no handoff between the corrupted pair and the
    # failure) -- per spec 3.3/plan Point 4, a purely-temporal path asserts
    # nothing, so D2 must not fire even though a "failure" technically exists later
    full_output = "A" * 200
    a = _event("a", "sa", 0, out_text=full_output)
    b = _event("b", "architect", 5, in_text=full_output[:50])  # NOT parent_id-linked to a
    c = _event("c", "qa", 3000, status="error")  # NOT parent_id-linked to b, no handoff either
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert hyps == []


def test_excludes_truncated_at_capture_handoffs():
    full_output = "A" * 200
    a = _event("a", "sa", 0, out_text=full_output)
    a.outputs.truncated_at_capture = True
    b = _event("b", "architect", 5, in_text=full_output[:50], parent_id="a")
    c = _event("c", "qa", 3000, status="error", parent_id="b")
    graph = build_graph([a, b, c], [])
    hyps = ContextCorruptionDetector().detect(graph)
    assert hyps == [], "capture-time truncation must be excluded from corruption verdicts (spec 2, 4.2 point 4)"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd perpetrator
uv run pytest tests/detectors/test_context_corruption.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'perpetrator.detectors.context_corruption'`.

- [ ] **Step 3: Implement `ContextCorruptionDetector`**

`perpetrator/src/perpetrator/detectors/context_corruption.py`:

```python
from __future__ import annotations

import networkx as nx

from perpetrator.extraction import extract_handoffs
from perpetrator.graph import CausalGraph, path_confidence
from perpetrator.models import Event, Evidence, RootCauseHypothesis

DEFAULT_LOSS_THRESHOLD = 0.5
DEFAULT_WEAK_MATCH_THRESHOLD = 0.15
MAX_CORRUPTION_CONFIDENCE = 0.9


def _is_failure(event: Event) -> bool:
    """status != 'ok' (LLM/API-level, spec 3.1) OR outcome == 'failure'
    (business-level -- populated only if the caller applied an outcome
    policy via perpetrator.adapters, spec 3.1/4.5 amendment, plan's Point 1).
    D2 never computes outcome itself."""
    return event.status != "ok" or event.outcome == "failure"


def _find_downstream_failure(graph: CausalGraph, from_event_id: str) -> Event | None:
    """First failing Event reachable from from_event_id, earliest by t_start."""
    if from_event_id not in graph.graph:
        return None
    descendants = nx.descendants(graph.graph, from_event_id)
    failures = [graph.events_by_id[node_id] for node_id in descendants if _is_failure(graph.events_by_id[node_id])]
    if not failures:
        return None
    return min(failures, key=lambda e: e.t_start)


class ContextCorruptionDetector:
    """D2 (spec 4.5): a handoff that lost more than loss_threshold of its
    source content (or lost specific structured fields), where a downstream
    event subsequently failed. Runs its OWN internal extract_handoffs pass
    at weak_match_threshold, separate from whatever data_flow edges already
    exist in the graph -- Extraction's shipped default (0.5, spec/Week 3
    measured baseline) silently drops handoffs this lossy entirely (measured
    directly: the spec's own SA->Architect truncation demo scores 0.283,
    below 0.5), so there would otherwise be nothing here to examine. The
    corruption->failure path's confidence goes through path_confidence()
    (Task 4) -- a path connecting the two ONLY via temporal edges does not
    fire at all (spec 3.3, plan's Point 4), not at a low confidence."""

    name = "context_corruption"

    def __init__(self, loss_threshold: float = DEFAULT_LOSS_THRESHOLD, weak_match_threshold: float = DEFAULT_WEAK_MATCH_THRESHOLD):
        self.loss_threshold = loss_threshold
        self.weak_match_threshold = weak_match_threshold

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]:
        events = list(graph.events_by_id.values())
        weak_handoffs = extract_handoffs(events, text_similarity_threshold=self.weak_match_threshold)

        hypotheses: list[RootCauseHypothesis] = []
        for h in weak_handoffs:
            if h.loss_report.truncated_at_capture_involved:
                continue
            lossy = h.loss_report.fraction_transferred < self.loss_threshold or bool(h.loss_report.lost_fields)
            if not lossy:
                continue
            if h.to_event_id not in graph.graph:
                continue

            failure = _find_downstream_failure(graph, h.to_event_id)
            if failure is None:
                continue

            path = nx.shortest_path(graph.graph, h.to_event_id, failure.id)
            chain_confidence = path_confidence(graph, path)
            if chain_confidence is None:
                continue  # only a temporal-only path connects source to failure -- not a claim (spec 3.3)

            chain = [h.from_event_id] + path
            confidence = min(MAX_CORRUPTION_CONFIDENCE, h.confidence, chain_confidence)

            lost_note = f" (lost fields: {', '.join(h.loss_report.lost_fields[:5])})" if h.loss_report.lost_fields else ""
            failure_signal = "status" if failure.status != "ok" else "outcome"
            narrative = (
                f"Handoff {h.from_event_id} -> {h.to_event_id} transferred only "
                f"{h.loss_report.fraction_transferred:.0%} of the source event's content{lost_note}; "
                f"a downstream failure (event {failure.id}, {failure_signal}-signaled) was reached "
                "from this handoff via the causal graph."
            )
            hypotheses.append(RootCauseHypothesis(
                chain=chain,
                failure_type="context_corruption",
                confidence=confidence,
                narrative=narrative,
                evidence=[
                    Evidence(event_id=h.from_event_id, quote=h.carried_content[:300], field="outputs"),
                    Evidence(event_id=failure.id, quote=f"status={failure.status} outcome={failure.outcome}", field=failure_signal),
                ],
                detector=self.name,
            ))
        return hypotheses
```

Update `perpetrator/src/perpetrator/detectors/__init__.py`:

```python
from __future__ import annotations

from perpetrator.detectors.base import Detector
from perpetrator.detectors.loop import LoopDetector
from perpetrator.detectors.context_corruption import ContextCorruptionDetector

__all__ = ["Detector", "LoopDetector", "ContextCorruptionDetector"]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/detectors/test_context_corruption.py -v
```

Expected: PASS, all 5 tests green.

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/detectors/
git commit -m "feat: implement ContextCorruptionDetector (D2, spec 4.5) with status+outcome failure signal"
```

---

### Task 10: D2 validated against Corpus v1's injection traces (with the NoOB outcome adapter applied) + findings doc

**Files:**
- Test: `perpetrator/tests/detectors/test_context_corruption_corpus_v1.py`
- Create: `research/week4/context-corruption-calibration.md`

**Interfaces:**
- Consumes: `parse_trace_file`, `extract_handoffs` (Extraction, existing), `build_graph` (Task 4), `apply_outcome_policy`/`noob_outcome_policy` (Task 3), `ContextCorruptionDetector` (Task 9).
- Produces: the corpus-level proof for D2 — including, now, a real positive hit on the killer-demo trace, not just a documented gap.

**Change from the previous draft:** the graph is now built from **real, default-threshold** `extract_handoffs(result.events)` (not an empty handoff list) — D2's own internal weak-match pass still finds the specific corrupted handoff (default threshold misses it), but the *rest* of the graph now has genuine `data_flow` connectivity for the downstream-reachability check, which is what makes the killer-demo trace fire (see plan's "Point 1" section for the verified end-to-end path).

- [ ] **Step 1: Write the corpus test**

`perpetrator/tests/detectors/test_context_corruption_corpus_v1.py`:

```python
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.adapters import apply_outcome_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors.context_corruption import ContextCorruptionDetector

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def _detect(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    handoffs = extract_handoffs(events)  # REAL default-threshold extraction, not empty
    graph = build_graph(events, handoffs)
    return ContextCorruptionDetector().detect(graph)


def test_negative_control_does_not_hallucinate_corruption():
    # week2-fix-3-todo-inject.json: injection fired (confirmed at trace level,
    # truncate_sa:0.4) but the stub-QA path never reads the corrupted content --
    # noob_outcome_policy correctly finds no failure-report call anywhere in this
    # trace (verified in Task 3 against all 14 traces), so there is no downstream
    # failure signal for D2 to (wrongly) chain to
    hyps = _detect("week2-fix-3-todo-inject.json")
    assert hyps == [], "known negative control -- injection had no downstream effect, D2 must not invent one"


def test_positive_injection_trace_fires_at_low_confidence():
    # week2-fix-4-wordcount-inject.json: the killer-demo trace. Real injected
    # corruption (truncate_sa:0.25) caused a genuine QA failure -- noob_outcome_policy
    # finds it, and the corrupted handoff's graph path to that failure event is
    # verified to be a MIX of temporal and data_flow edges (not purely temporal),
    # so it fires per plan's Point 4 -- at confidence ~0.2, honestly reflecting
    # the weakest link in that specific path.
    hyps = _detect("week2-fix-4-wordcount-inject.json")
    assert hyps, "expected the killer-demo trace to fire now that the outcome signal and temporal-fallback bug are fixed"
    assert all(0.15 <= h.confidence <= 0.3 for h in hyps), (
        f"expected confidence in the ~0.2 band (temporal-edge bottleneck), got {[h.confidence for h in hyps]}"
    )
```

- [ ] **Step 2: Run the test**

```bash
cd perpetrator
uv run pytest tests/detectors/test_context_corruption_corpus_v1.py -v
```

Expected: PASS, both tests green. If `test_positive_injection_trace_fires_at_low_confidence` fails on the confidence band specifically (not on `hyps` being empty), adjust the asserted band to match measured reality and update the findings doc below with the corrected number — the *qualitative* claim (fires, low confidence, driven by a temporal-edge bottleneck) was verified during design; the exact float was computed from a hand-built approximation of `build_graph`, not from the real implementation, so a small numeric drift here is expected and should be reconciled, not treated as a design failure.

- [ ] **Step 3: Write the findings doc**

`research/week4/context-corruption-calibration.md`:

```markdown
# D2 ContextCorruptionDetector — findings against Corpus v1 (Week 4)

## Two blockers found during design, both resolved before implementation

**1. Extraction's default threshold drops the spec's own flagship demo scenario.**
Measured directly: `sa->architect` in `week2-fix-4-wordcount-inject.json`
(real `FAULT_INJECT=truncate_sa:0.25`) scores a 0.283 block-match fraction
under `match_text` -- below the default `text_similarity_threshold=0.5`, so
`extract_handoffs()`'s default call returns **no `Handoff` at all** for this
pair. Resolved by having `ContextCorruptionDetector` run its own internal
`extract_handoffs(events, text_similarity_threshold=0.15)` pass, kept fully
separate from Week 3's shipped default and measured precision/recall
baseline (`research/week3/extraction-baseline.md`).

**2. `Event.status` alone gives D2 no real corpus coverage -- resolved architecturally, not documented as a permanent gap.**
QA pass/fail is business-logic content inside a message payload, not
`schema_v1`'s `status` field. Resolved by adding `Event.outcome` (spec 3.1
amendment) plus an explicit, pluggable adapter layer
(`perpetrator.adapters`) -- `noob_outcome_policy` is one framework-specific
example, validated against all 14 Corpus v1 traces (zero false positives/
negatives against manifest.json's ground-truth labels, see
`tests/adapters/test_noob_policy_corpus_v1.py`). See `PERPETRATOR_SPEC.md`
§3.1/§4.5 and the Week 4 plan's "Point 1" section for the full architectural
reasoning, including why a generic content heuristic was rejected.

## A second, independent bug found while verifying the fix end to end

Graph Builder's original temporal-fallback rule checked a node's overall
in-degree, not the specific `(prev, cur)` pair -- this silently fragmented
the chronological backbone whenever an unrelated `data_flow` edge landed on
a node first, which is exactly what happens once real (not empty) handoffs
are fed into `build_graph` for this trace. Fixed in Task 4 (`has_edge`
per-pair check). Without this fix, the corrupted handoff's path to the real
QA failure event was unreachable even with the outcome signal in place.

## Consequence for the two calibration traces

- `week2-fix-3-todo-inject.json` (negative control): `ContextCorruptionDetector`
  correctly reports nothing -- `noob_outcome_policy` finds no failure-report
  call anywhere in this trace (the stub-QA path never produces one), so
  there is no downstream failure signal to chain to. Correct, and for the
  right reason: the injection genuinely had no observable effect, not
  "no signal happened to exist."
- `week2-fix-4-wordcount-inject.json` (positive, the killer-demo trace):
  `ContextCorruptionDetector` **now fires**, at confidence ~0.2. The
  corrupted handoff's graph path to the real QA failure event mixes
  temporal and data_flow edges -- not purely temporal -- so it clears
  `path_confidence()`'s bar (spec 3.3, plan's Point 4), but the temporal
  hop(s) in that specific path are the bottleneck, honestly capping the
  result at a low number rather than a high one. This is the intended
  behavior, not a compromise: the causal claim is real but weakly evidenced
  on this particular trace's captured connectivity.

## What was deliberately NOT done

D2 does not parse NoOB's QA-verdict JSON content directly. `noob_outcome_policy`
matches a fixed system-prompt marker (`"DID NOT pass"`) that only ever
appears on the failure-report call itself -- it never inspects or parses
the verdict's own JSON body, so it is unaffected by
`research/week3/extraction-baseline.md`'s malformed-JSON case. It is still
an explicit, narrow, NoOB-specific string match, which is exactly why it
lives in `perpetrator.adapters.noob` and is applied only when a caller opts
in -- never inside `perpetrator.ingest` or any detector.
```

- [ ] **Step 4: Commit**

```bash
git add perpetrator/tests/detectors/test_context_corruption_corpus_v1.py research/week4/context-corruption-calibration.md
git commit -m "test: validate ContextCorruptionDetector against Corpus v1 with NoOB outcome adapter applied -- killer demo now fires"
```

---

### Task 11: Merge layer (§4.6)

**Files:**
- Create: `perpetrator/src/perpetrator/detectors/merge.py`
- Modify: `perpetrator/src/perpetrator/detectors/__init__.py`
- Test: `perpetrator/tests/detectors/test_merge.py`
- Create: `research/week4/merge-tiebreakers-debt.md`

**Interfaces:**
- Consumes: `RootCauseHypothesis` (Task 2).
- Produces: `merge_hypotheses(hypotheses: list[RootCauseHypothesis], jaccard_threshold: float = 0.5) -> list[RootCauseHypothesis]`. Consumed by Task 12's integration test and (later, Week 5) the Reporter.

- [ ] **Step 1: Write the failing tests**

`perpetrator/tests/detectors/test_merge.py`:

```python
from perpetrator.models import Evidence, RootCauseHypothesis
from perpetrator.detectors.merge import merge_hypotheses


def _hyp(chain: list[str], failure_type: str, confidence: float, detector: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=chain, failure_type=failure_type, confidence=confidence,
        narrative=f"{failure_type} via {detector}",
        evidence=[Evidence(event_id=chain[0], quote="x", field="inputs")],
        detector=detector,
    )


def test_non_overlapping_hypotheses_both_survive():
    a = _hyp(["e1", "e2"], "loop", 0.5, "loop")
    b = _hyp(["e5", "e6"], "context_corruption", 0.7, "context_corruption")
    merged = merge_hypotheses([a, b])
    assert len(merged) == 2


def test_overlapping_hypotheses_merge_and_keep_both_failure_types():
    # spec 4.6's canonical case: a loop that contains a corruption
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert len(merged) == 1
    assert set(merged[0].failure_type.split("+")) == {"loop", "context_corruption"}


def test_merged_confidence_is_the_max_of_the_group():
    a = _hyp(["e1", "e2", "e3"], "loop", 0.4, "loop")
    b = _hyp(["e2", "e3", "e4"], "context_corruption", 0.8, "context_corruption")
    merged = merge_hypotheses([a, b], jaccard_threshold=0.3)
    assert merged[0].confidence == 0.8


def test_ranked_by_confidence_descending():
    a = _hyp(["e1"], "loop", 0.3, "loop")
    b = _hyp(["e9"], "context_corruption", 0.9, "context_corruption")
    merged = merge_hypotheses([a, b])
    assert [h.confidence for h in merged] == [0.9, 0.3]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd perpetrator
uv run pytest tests/detectors/test_merge.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'perpetrator.detectors.merge'`.

- [ ] **Step 3: Implement `merge_hypotheses`**

`perpetrator/src/perpetrator/detectors/merge.py`:

```python
from __future__ import annotations

from perpetrator.models import RootCauseHypothesis

DEFAULT_JACCARD_THRESHOLD = 0.5


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _merge_group(group: list[RootCauseHypothesis]) -> RootCauseHypothesis:
    if len(group) == 1:
        return group[0]
    all_chain_events: list[str] = []
    seen = set()
    for h in group:
        for event_id in h.chain:
            if event_id not in seen:
                seen.add(event_id)
                all_chain_events.append(event_id)
    failure_types = "+".join(dict.fromkeys(h.failure_type for h in group))  # stable order, dedup
    best = max(group, key=lambda h: h.confidence)
    evidence = [e for h in group for e in h.evidence]
    detectors = "+".join(dict.fromkeys(h.detector for h in group))
    narrative = " | ".join(h.narrative for h in group)
    return RootCauseHypothesis(
        chain=all_chain_events,
        failure_type=failure_types,
        confidence=best.confidence,
        narrative=narrative,
        evidence=evidence,
        detector=detectors,
    )


def merge_hypotheses(
    hypotheses: list[RootCauseHypothesis],
    jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
) -> list[RootCauseHypothesis]:
    """Spec 4.6: dedup overlapping hypotheses by Jaccard similarity of their
    event chains, keeping both failure_types on merge (a loop containing a
    corruption is the canonical case -- both detectors are right, spec
    4.6's own example); then rank by confidence descending. Specificity of
    failure_type and root-of-chain proximity to trace start (spec 4.6's
    other two ranking factors) are NOT implemented -- this is TRACKED DEBT,
    not a closed design decision (see research/week4/merge-tiebreakers-debt.md):
    Corpus v1 never produces two same-confidence hypotheses simultaneously,
    so there's nothing to validate a tie-breaker against yet. Revisit when
    Corpus v2 (Week 5, 30+ traces) can produce a real tie."""
    remaining = list(hypotheses)
    merged: list[RootCauseHypothesis] = []

    while remaining:
        current = remaining.pop(0)
        group = [current]
        still_remaining = []
        for other in remaining:
            if _jaccard(current.chain, other.chain) > jaccard_threshold:
                group.append(other)
            else:
                still_remaining.append(other)
        remaining = still_remaining
        merged.append(_merge_group(group))

    merged.sort(key=lambda h: h.confidence, reverse=True)
    return merged
```

Update `perpetrator/src/perpetrator/detectors/__init__.py`:

```python
from __future__ import annotations

from perpetrator.detectors.base import Detector
from perpetrator.detectors.loop import LoopDetector
from perpetrator.detectors.context_corruption import ContextCorruptionDetector
from perpetrator.detectors.merge import merge_hypotheses

__all__ = ["Detector", "LoopDetector", "ContextCorruptionDetector", "merge_hypotheses"]
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
uv run pytest tests/detectors/test_merge.py -v
```

Expected: PASS, all 4 tests green.

- [ ] **Step 5: Commit**

```bash
git add perpetrator/src/perpetrator/detectors/
git commit -m "feat: implement hypothesis merge layer (spec 4.6)"
```

- [ ] **Step 6: Write the tie-breaker debt doc**

`research/week4/merge-tiebreakers-debt.md`:

```markdown
# Merge layer tie-breakers — tracked debt, not a closed decision

Spec §4.6 specifies three ranking factors for merged hypotheses:
confidence, specificity of failure type, and proximity of the chain's root
to the start of the trace. `merge_hypotheses` (Week 4, `perpetrator.detectors.merge`)
implements only the first (confidence-descending).

**This is debt, to be revisited at Corpus v2 (Week 5, 30+ traces), not a
solved problem.** It was deferred, not dropped, because Corpus v1 never
produces two hypotheses with equal confidence to validate a tie-breaker
against -- implementing specificity/root-proximity logic now would be
unvalidated code shipped on faith. When Corpus v2 produces a real tie
(two hypotheses landing at the same confidence, requiring the other two
factors to rank them), implement and validate the remaining two factors
against that concrete case, and remove this document once resolved.
```

- [ ] **Step 7: Commit**

```bash
git add research/week4/merge-tiebreakers-debt.md
git commit -m "docs: record merge-layer tie-breaker deferral as tracked debt for Corpus v2"
```

---

### Task 12: End-to-end integration test (parse → extract → build_graph → detect → merge)

**Files:**
- Test: `perpetrator/tests/detectors/test_pipeline_integration.py`

**Interfaces:**
- Consumes: everything built in Tasks 1-11.
- Produces: no new production code — proves the full chain wires together and that `RootCauseHypothesis.confidence` is genuinely the min over supporting evidence end to end (Week 4 DoD: "confidence = min по рёбрам").

- [ ] **Step 1: Write the integration test**

`perpetrator/tests/detectors/test_pipeline_integration.py`:

```python
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.adapters import apply_outcome_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import LoopDetector, ContextCorruptionDetector, merge_hypotheses

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def test_full_pipeline_runs_end_to_end_on_a_loop_trace():
    result = parse_trace_file(CORPUS / "week2-run-8-expense.json")
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)

    raw_hypotheses = LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph)
    merged = merge_hypotheses(raw_hypotheses)

    assert merged, "expected at least the known loop hit on week2-run-8-expense.json"
    for h in merged:
        assert 0.0 <= h.confidence <= 1.0
        assert h.evidence, "every hypothesis must carry evidence (spec 3.4: evidence обязателен)"
        for e in h.evidence:
            assert e.event_id in graph.events_by_id, "every piece of evidence must address a real event"


def test_full_pipeline_runs_end_to_end_on_the_killer_demo_trace():
    # week2-fix-4-wordcount-inject.json -- with the outcome adapter applied,
    # this should now produce at least one context_corruption hypothesis
    # (Task 10), and D1 also fires on it (Task 8's known N=2 hit)
    result = parse_trace_file(CORPUS / "week2-fix-4-wordcount-inject.json")
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)

    raw_hypotheses = LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph)
    merged = merge_hypotheses(raw_hypotheses)

    failure_types = {ft for h in merged for ft in h.failure_type.split("+")}
    assert "context_corruption" in failure_types, "expected the killer demo to produce a context_corruption hypothesis end to end"


def test_full_pipeline_runs_end_to_end_on_a_clean_run_without_crashing():
    # week2-run-1-todo.json is a stub-qa-pass clean run -- not a "normal
    # baseline" per spec 6's documented gap, but it must not crash either detector
    result = parse_trace_file(CORPUS / "week2-run-1-todo.json")
    events = apply_outcome_policy(result.events, noob_outcome_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)

    raw_hypotheses = LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph)
    merged = merge_hypotheses(raw_hypotheses)
    assert isinstance(merged, list)  # no crash is the assertion; hits/misses aren't claimed either way
```

- [ ] **Step 2: Run the test**

```bash
cd perpetrator
uv run pytest tests/detectors/test_pipeline_integration.py -v
```

Expected: PASS, all 3 tests green.

- [ ] **Step 3: Run the full test suite to confirm no regressions**

```bash
uv run pytest -v
```

Expected: PASS, every test in the package green (existing Week 1-3 tests plus everything added this week).

- [ ] **Step 4: Commit**

```bash
git add perpetrator/tests/detectors/test_pipeline_integration.py
git commit -m "test: end-to-end integration test for Graph Builder + D1 + D2 + merge (Week 4 DoD) -- killer demo verified"
```

---

### Task 13: Update spec changelog

**Files:**
- Modify: `PERPETRATOR_SPEC.md`

**Interfaces:**
- None — documentation only, following the pattern already established after Weeks 1-3 (spec header line 4). Note: the *substantive* spec amendments for this week (§3.1 `Event.outcome`, §3.3's temporal-chain clarification, §4.5's D2/adapters update) were already applied directly to `PERPETRATOR_SPEC.md` as part of this plan's revision, before Task 1 started — this task only bumps the version/changelog line once the week's implementation is actually complete.

- [ ] **Step 1: Bump the version line**

In `PERPETRATOR_SPEC.md`, change the version header line from `v0.5` to `v0.6` and append a new changelog clause describing what shipped this week (Graph Builder, D1, D2, merge layer, the outcome-adapter architecture, and the two bugs found and fixed during verification — the temporal-fallback per-pair bug and the D2 failure-signal gate). Write the exact clause once implementation is complete and the real numbers (e.g. D2's measured confidence on the killer-demo trace) are known from Task 10's actual test run, rather than copying the plan's estimated ~0.2 verbatim.

- [ ] **Step 2: Commit**

```bash
git add PERPETRATOR_SPEC.md
git commit -m "docs: Week 4 spec changelog -- Graph Builder + D1 + D2 + merge layer + outcome adapters"
```

---

## Self-review notes (spec coverage check)

- §4.4 Graph Builder: Tasks 4-5 (structural/data_flow/temporal edges with the per-pair fallback fix, `path_confidence`, JSON+GraphML serialization).
- §3.1 `Event.outcome` + §4.5 adapter-layer amendment: Task 2 (field), Task 3 (mechanism + NoOB policy, validated against all 14 corpus traces).
- §3.3 temporal-chain rule enforced in code, not just stated in prose: Task 4's `path_confidence`, used by both Task 7 (D1) and Task 9 (D2).
- §4.5 D1: Tasks 6-8 (signature, node-visit grouping, detection, corpus validation + calibration doc, explicit product decision on N=2 recorded).
- §4.5 D2: Tasks 9-10 (weak-match pass, status+outcome failure corroboration, corpus validation — now including a real positive hit on the killer-demo trace — + findings doc).
- §4.6 Merge layer: Task 11 (Jaccard dedup, combined failure_type, confidence-descending ranking; specificity/root-proximity tie-breakers explicitly tracked as debt for Corpus v2 in a dedicated findings doc, not just an inline comment).
- §3.4 RootCauseHypothesis/Evidence models: Task 2.
- §4.8 stack additions (networkx, xxhash): Task 1.
- §7 Week 4 DoD ("Loop-кейсы корпуса детектируются; граф сериализуется; confidence = min по рёбрам"): Task 8 (loop cases), Task 5 (serialization), Task 12 (confidence is a real min end-to-end, including the killer-demo trace now firing).
- Reporter (§4.7), redaction (§5.1), corpus expansion to 30+ (§6): explicitly out of scope, Week 5 per the (adjusted) plan.

## Open items carried forward (not blocking, tracked explicitly)

- Merge-layer tie-breakers (specificity, root-proximity) — `research/week4/merge-tiebreakers-debt.md`, Task 11.
- D1's threshold-calibration gap (no Corpus v1 example past N=2 in either direction) — `research/week4/loop-threshold-calibration.md`, Task 8.
- D2's chain-finding uses `nx.shortest_path` (shortest by hop count), not a "widest path" / maximum-bottleneck-confidence search — a stronger alternative path with higher minimum confidence could theoretically exist and go unused. Not implemented this week (no corpus case currently distinguishes the two); worth a one-line note if Corpus v2 surfaces a case where it matters.
