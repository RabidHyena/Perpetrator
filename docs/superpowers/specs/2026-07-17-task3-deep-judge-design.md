# Task 3 (`--deep` judge) — real build design

**Status:** approved by controller 2026-07-17, supersedes the obsolete Task 3.1–3.6 text in `docs/superpowers/plans/2026-07-16-week5-consolidation-d3-deep.md`. That plan's status addendum (top of file) explains why: the original text targeted `week2-fix-4-wordcount-inject.json` (whose failure is a Docker-404, not corruption) and never specified the actual blocking work (new ingest row, candidacy-predicate gap, leak-proof checker).

**Context this design is built on:** Task 1 (TransferMechanics consolidation) and Task 2 (D3 cost gate) are complete and committed (`c038d7e..c263fc4`). The addressed-injection substrate — `research/week5/langgraph_chain_inject.py` (3-node LangGraph chain, `Command(goto=...)` addressing, F4="beryllium prism" cut writer→checker) and `research/week5/langgraph_differential.py` (causal-attribution differential, currently CLEAN on a deterministic checker) — already exists and is proven at the mechanism level. This design turns that substrate into an actual engine-read, judge-attributed demo.

## Goal

Build the `--deep` LLM-judge layer for real: ingest the addressed-injection trace, make the loss visible to D2, get a genuine (leak-proof) downstream failure, and run a live semantic judge that attributes the failure to the right lost content — reasoning read by a human, not just a boolean flag.

## Non-goals (out of scope this task)

- `goto`-span parsing (measured unnecessary: `prune_candidates`'s existing depth-window pairing finds the loss from plain `execute_task` events alone). Tracked as follow-up debt, not built speculatively.
- Any change to `Event.transfer` / D1 / TransferMechanics for this substrate — the chain is linear, no fan-out/cycle exists to detect.
- Publishability, Reporter, CLI, corpus expansion — same Global Constraints as the rest of the Week 5 plan.
- OpenAI Swarm or any other framework's handoff shape — this is one substrate, not an ecosystem survey.

## Key measured findings that drove this design (not assumptions)

1. **The "addressed edge" is not where the loss is.** `writer→checker` (the literal `goto`-addressed transfer) measures `fraction_transferred=1.0` — correctly: the fact was dropped *inside* `writer_node`, between its own input (15 facts) and its own addressed output (14 facts), not in the wire transfer. The loss is only visible on `researcher→checker` (`fraction≈0.951`), which `prune_candidates`'s existing 10-event lookback window already generates as a candidate pair without any code change. Verified by manually constructing `Event`s from the raw trace and running the current, unmodified `match_text` — see the conversation record; not re-derived from a note.
2. **D2's candidacy predicate has a real gap the addendum didn't mention.** `DEFAULT_LOSS_THRESHOLD = 0.5`; candidacy is `fraction_transferred < loss_threshold or bool(lost_fields)`. A single cut fact out of fifteen (`fraction=0.951`) clears neither the fraction gate nor the (structured-mode-only) `lost_fields` exemption. Without extending the predicate, this substrate produces zero D2 candidates even with a working ingest row and correct loss reconstruction.
3. **The current checker is a ground-truth oracle whose output leaks the answer** (`"FAIL missing=['F4']"`). A judge asked to pick between candidates when the failure signal already names the culprit proves nothing about semantic reasoning. A genuine demo needs the failure signal to describe a *symptom*, never the fact.

## Task breakdown

Seven sub-tasks, `3.1`–`3.7`, each depending only on what precedes it. Execution order is fixed: **Task 1 → Task 2 → 3.1 → 3.2 → 3.3 (gate) → 3.4 → 3.5 (gate) → 3.6 → 3.7 (live, key required)**. The two gates (3.3, 3.5) are hard stops — nothing downstream is built on an unmeasured predicate or a leaking checker.

### 3.1 — Ingest row for LangGraph task spans

New `perpetrator/src/perpetrator/ingest/schema_langgraph_task.py`: `detect()` matches `gen_ai.operation.name == "execute_task"` with `gen_ai.task.input` or `gen_ai.task.output` present (a shape `schema_v1.detect()` never matches, since it keys on `gen_ai.{input,output}.messages`). `build_event()` parses the `{"inputs"/"outputs": {...}}` wrapper into one `PayloadMessage` per direction (JSON-serialized state dict, `is_json=True`), reuses the `execute_task <name>_node` agent-naming convention already in `schema_v1.derive_agent` (this substrate's node names already fit it). Registered as a second entry in `dispatch.py`'s `_SCHEMA_ROWS` — the version-matrix extension point that already exists for exactly this purpose, per its own comment ("Add a new row by appending here").

Verify: `parse_trace_file` on both `langgraph_command_trace.json` and `langgraph_chain_inject_trace.json` now yields >0 events (currently 0, per the probe findings), with correct agent names and content on all 3 (or more) nodes. Corpus v1 (schema_v1's own traces) unaffected — new row, no existing row touched.

### 3.2 — `lost_spans`

Unchanged from the original plan's Task 3.1 design: `LossReport.lost_spans: list[str]`, contiguous-run reconstruction of unmatched blocks in `extraction/text.py` (`_contiguous_lost_spans`). Purely additive to the model and to `match_text`'s return value — D2's candidacy predicate isn't touched in this step, so Corpus v1's golden snapshot (Task 1's gate) must still `MATCH` after this step alone.

### 3.3 — D2 candidacy extension (the one detector-behavior change) — GATE

Change: `context_corruption.py`'s `lossy = fraction_transferred < loss_threshold or bool(lost_fields) or bool(lost_spans)` (mirrors the existing `lost_fields` exemption; `lost_spans` is the same kind of signal for text mode).

**Mandatory measurement protocol, in order:**
1. Golden snapshot BEFORE = Task 1's existing snapshot (unaffected by 3.2's additive change).
2. Apply the predicate change, regenerate the snapshot, diff against BEFORE.
3. Enumerate every *new* `corruption_candidates` entry across all 14 Corpus v1 traces.
4. Read each new candidate's `lost_spans` by eye: genuine loss vs. noise (boilerplate fragment, formatting artifact, harmless routine truncation).
5. **If any new candidate is noise:** stop and show the controller before narrowing the predicate — do not narrow unilaterally. Likely narrowing shape: a minimum-length or minimum-non-trivial-content gate on `lost_spans`. Re-run steps 2–4 after any change.
6. Negative control: at least one clean-handoff trace must show `lost_spans == []` and zero new candidates.
7. Document the full measurement in `research/week5/task3-candidacy-extension-gate.md` (before/after candidate counts per trace, eye-review verdicts, any narrowing applied and why) — same rigor as `cost-data-gate.md`.

**This gate must read CLEAN (or be explicitly resolved with the controller) before 3.4 or anything later is built on the extended predicate.**

### 3.4 — D2 evidence cites lost content

Unchanged from the original plan's Task 3.2 design: append `Evidence(event_id=..., quote=lost_material[:2000], field="lost_content")` when `lost_fields`/`lost_spans` is non-empty. Declared behavior change (evidence arrays grow, chains/confidences must not move) — paired with 3.3's snapshot regeneration rather than a second one.

### 3.5 — Checker-outcome signal + LLM `checker_node` — GATE

**`checker_node` redesign.** Real nemotron call replacing the `preserved()` oracle. Two-part output, mirroring NoOB's `tester.py` pattern (LLM free text + a separate hardcoded gate — never LLM-JSON-parsing for the verdict):
- Prompt frames the check as general documentation-completeness review ("does the optical system section fully specify component materials?"), **never** a diff against a fact list — the LLM only ever sees the actual draft text, so it is structurally unable to name content it never received (stronger than "instructed not to name it").
- Response ends with a fixed marker (`COMPLETENESS: PASS` / `COMPLETENESS: FAIL`) read by a small deterministic Python function via plain string match.
- The free-text portion is expected to describe the *symptom* (e.g. "the optical path description omits the material of a key component") without naming F4/beryllium.

**New outcome policy:** `chain_inject_outcome_policy(event) -> Literal["success","failure"]|None`, matches `event.agent == "checker"` + the deterministic marker — same reliability pattern as `noob_outcome_policy` (gate on a fixed string the code emits, not on interpreted LLM content).

**Mandatory differential re-verification, live, multiple runs:**
1. Re-run `langgraph_differential.py`'s control/injection pair through the new LLM `checker_node`.
2. Run multiple times (nemotron is stochastic); record every `checker_raw` output for both control and injection.
3. Confirm: control → `PASS` consistently; injection → `FAIL` consistently, **and grep-verified** that no run's free text contains "F4" or "beryllium" (not eyeballed).
4. If injection doesn't fail reliably, tighten the completeness rubric — never to the point of naming the fact, which would reopen the leak.
5. Document verbatim outputs in `research/week5/checker-differential-live.md`.
6. Re-run extraction on the full trace; confirm `writer→checker`/`researcher→checker` `loss_report` is byte-identical to 3.3/3.4's measurement — the LLM-checker-doesn't-affect-D2's-upstream-view claim, measured, not assumed.

**This gate must show clean `checker_raw` output (no leak) before 3.7 runs the judge.**

### 3.6 — Judge core (offline)

Unchanged from the original plan's Task 3.3 design — never invalidated by the addendum, only its target trace was. `perpetrator/src/perpetrator/deep/{__init__,prompt,judge}.py`: `JudgeClient` Protocol (`complete(prompt) -> str`), `build_judge_prompt()` (pure, deterministic, offline), `JudgedCandidate`/`JudgeVerdict` models (ranking-first; `decisive` is the flagged special case; `abstention_reason` for genuine ambiguity), `judge_candidates()` with payload-hash caching over the candidate-set prompt (spec 3.3's per-pair caching generalized to a set, documented as a deviation). All tests use a `FakeClient` — zero network in this task. Test cases carry over from the original plan largely as-is (substrate-agnostic): ranking + decisive flag, ambiguity preservation, caching, malformed-output handling, empty-candidate short-circuit.

### 3.7 — Live gate (key required) + fixture replay + offline invariant + spec

**Substrate:** the injection trace with the 3.5 LLM `checker_node` — never `wordcount-inject`.

1. `NvidiaJudgeClient` (design unchanged from the original plan's Task 3.4: lazy `openai` import inside `__init__`, `NVIDIA_API_KEY` from `os.environ` only, never touches `.env`, `max_tokens=8192` for the reasoning model, `research/week3/canary/crew_app.py`'s provider/model).
2. Build the candidate set: full pipeline (ingest → outcome/transfer policies → extract → D1/D2 → merge) on the injection trace.
3. Build `failure_description` from the checker's actual free-text symptom description (3.5's live output) — never a hand-written summary, never the old oracle's output.
4. One live judge call, cached, verdict recorded to `research/week5/fixtures/chain_inject_verdict.json` (raw response only, never the key).
5. **Present to the controller verbatim, before writing anything conclusive:** the full candidate list with confidences; the judge's full ranked output with reasoning per candidate; an assessment of whether the top-ranked reasoning is *causally* connected to the actual lost content or merely coincidental — `decisive=True` alone is not sufficient evidence.
6. Classify per the asymmetry rule: correct pick + causally sound reasoning → idea works, proceed. Miss or shallow reasoning → inconclusive (check `max_tokens`/`temperature` artifacts first, rerun), record as "inconclusive on weak model, recheck on frontier" — never "idea failed". Coherent `decisive=False` → genuine ambiguity finding, not tuned away.
7. Fixture-replay regression test (`RecordedClient`, same design as the original plan's Task 3.5).
8. Offline-invariant test (same design as the original plan's Task 3.6: socket-intercept on the full pipeline, no CLI, per decision D-5).
9. Spec updates: §3.3 (judge promoted from roadmap to implemented, ranking-first documented, caching deviation documented), §4.5 (D2's paragraph replaced with the measured Phase-1 result), §4.2 point 4 (`lost_spans` implemented, `lost_sections` still not), version bump + changelog line.

## Testing strategy summary

- 3.1: parse-level assertions on both existing probe traces (event count, agent names, content).
- 3.2: unit tests on `_contiguous_lost_spans` + `match_text` (mirrors the original plan's Task 3.1 tests).
- 3.3: golden-snapshot diff + a corpus-wide measurement document, not unit tests alone.
- 3.4: unit test asserting `lost_content` evidence field presence + snapshot diff restricted to evidence arrays.
- 3.5: live differential document (checker_raw outputs, grep-verified) — this is evidence, not a pytest assertion, since it's inherently a live/stochastic measurement; a pytest-level regression can assert the deterministic marker-parsing function's behavior on canned LLM outputs.
- 3.6: full offline unit suite with `FakeClient`, no network.
- 3.7: one live call (by hand, key required), fixture-replay regression test, offline-invariant test with socket interception.

## Open debt this design deliberately does not pay

- `goto`-span parsing (not needed for this demo; revisit if a future D1/loop check on this substrate needs addressed-edge information).
- `lost_sections` (true structural/markdown section detection) — `lost_spans` covers the judge's current need.
- Predicate narrowing shape for 3.3, if noise appears, is deliberately left open pending the actual corpus-wide measurement — a specific narrowing rule is not pre-committed here.
