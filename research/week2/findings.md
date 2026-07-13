# Week 2 findings — Corpus v1 generation (Task 5)

## Stack routing: static-web is a QA stub, not a real pass — calibration-critical

`tester.py`'s `qa_node` has two paths, selected by `graph_utils.classify_stack(target_stack)`
(itself driven by the free-text `target_stack` **Architect** writes into its own JSON output,
not by the idea's own wording directly):

- **`static-web`** — auto-pass fast path (`tester.py:145`): checks only that `index.html`'s
  `<script src>`/`<link href>` references exist among the generated files. **No `run_tests()`
  call, no Docker, no functional test execution at all.**
- **Everything else** (`python-api`, `python-cli`, `python-lib`, `node-api`, `go`, `rust`,
  `java`, `generic`) — real QA: Docker sandbox, install commands, actual test execution
  (`pytest`/`node test.js`/`go test`/`cargo test`/`mvn test`), up to 3 `run_tests()` calls.

**Both of this batch's "clean" traces (`week2-run-1-todo`, `week2-run-9-recipe`) landed on
`static-web` and were auto-passed without ever running a real test.** They were originally
labeled `clean_baseline` in `manifest.json`; this was wrong and has been corrected to
`stub_qa_pass`. **This corpus does not currently contain a single trace that passed a real,
test-executing QA check** — every real-QA-stack trace observed (7 of 10 main-batch runs, plus
both `max_iterations=2` backfill attempts) either timed out inside the qa→code_fixer→reflect
loop or never got past the first QA failure within budget. This matters for Week 3: a detector
calibrated against "clean pass" using `week2-run-1-todo`/`week2-run-9-recipe` as reference would
actually be calibrating against the *shallowest possible QA path*, not a representative normal
run. Any Week 3 work that needs a genuine clean-pass-under-real-QA reference must generate one
explicitly — it is not present in Corpus v1 as delivered.

## Real-QA stack timing (main batch, `max_iterations=5`, no injection)

Time from `sa_node` start to the first `qa_node` verdict, for the 7 real-QA-stack traces:

| Idea | Stack | SA start -> first QA verdict |
|---|---|---|
| wordcount | python-cli | 1609s |
| kanban | python-api | 1997s |
| expense | python-cli | 2262s |
| urlshort | python-api | 2696s |
| jobqueue | node-api | 2761s |
| mdsite | node-api | 2908s |
| bookmarks | python-api | 3068s |

All 7 consumed the large majority of the 3600s budget just to reach a first QA verdict,
regardless of idea "simplicity" — the cost driver is the stack category (real QA is
inherently much more expensive than the static-web stub: heavier test-writing, heavier
`reflect` review, real Docker install+test execution), not idea complexity per se.

**Run-to-run variance on the identical idea is large enough to make timing-based idea
selection unreliable**: `wordcount`'s main-batch run reached first QA in 1609s; the same
idea text, re-run later (`week2-fix-2-wordcount`, `max_iterations=2` backfill), took 3343s
to reach the same point — more than double, on nemotron latency variance alone.

## Backfill attempt 1: capping `max_iterations=2` on already-complex ideas (failed)

Hypothesis: bounding the qa→code_fixer loop to exactly one round (`max_iterations=2`,
`replan_enabled=false` — verified from `route_after_qa`/`qa_node` code: `iteration` increments
in `qa_node` *before* the routing check, so `max_iterations=2` allows exactly one
code_fixer round before a forced `output_node`) would produce a complete "positive-fix" trace
(entered `code_fixer_node`, exited to `output_node`) within budget, using two ideas already
known to reach `code_fixer_node` in the main batch (`bookmarks`, `wordcount`).

**Both failed identically**, timing out at ~3600s **during the fixer round following the
first QA failure** — not because two rounds were needed, but because the *initial* phase
(BA→SA→Architect→file-gen→test_writer→reflect→first QA) alone consumed 88-93% of the entire
budget before the fixer ever started. Bounding iteration count does not help when the
bottleneck is wall-clock cost of the phase *before* the loop, not the loop's iteration count.
See `manifest.json`'s `week2-fix-1-bookmarks`/`week2-fix-2-wordcount` entries
(`class: code_fixer_loop_truncated_capped_iterations`) for full detail.

## FAULT_INJECT ground-truth mechanism: validated

`week2-fix-3-todo-inject` (`FAULT_INJECT=truncate_sa:0.4`, `max_iterations=2`,
`replan_enabled=false`) — verified directly against the captured trace (not application
logs), per the three-point checklist:

1. **Ratio**: SA's real span output was 4601 chars; Architect's input embedded exactly 1840
   chars of it (ratio 0.3999, matching the configured 0.4 within integer-truncation rounding).
2. **Determinism**: the 1840 chars Architect received are an exact, byte-for-byte prefix of
   SA's real output — a deterministic head-cut, not an arbitrary slice. Verified by growing a
   prefix-match window between the two spans' raw content.
3. **No truncation marker**: scanned the full trace for `...`, `[truncated`, `TRUNCAT`, `…`,
   `truncated_at_capture` — the only hits are unrelated (LLM-authored JSON-example ellipses,
   and NoOB's own pre-existing `arch_plan`-display truncation marker in file-generator
   prompts, used regardless of injection). Neither appears anywhere near SA's own output span
   or the embedded truncated content in Architect's input; the exact cut boundary is a bare
   mid-sentence break with no added text. This confirms the injection is undetectable as an
   artifact by any marker-based heuristic — safe as a Week 3 ground-truth mechanism for D2.

**However, this specific run had no observable downstream effect**: Architect classified the
idea as `static-web`, routing to the QA stub (see above) — QA passed in 0s regardless of the
corrupted spec, and `code_fixer_node` was never invoked. The injection mechanism is proven
sound; this idea/stack combination just doesn't produce a detectable failure through it.

## Positive-fix trace obtained: `week2-fix-4-wordcount-inject`

Retried on `wordcount` (reliably routes to `python-cli`, a real-QA stack, unlike
`todo`/`recipe`'s `static-web` stub) with a more aggressive `FAULT_INJECT=truncate_sa:0.25`
plus `max_iterations=2`/`replan_enabled=false`. This succeeded:

- SA start -> first QA verdict: ~1522s (fast enough this run to leave real budget for the fix
  round — the same idea took 3343s in the earlier `max_iterations=2` backfill attempt on
  `bookmarks`/`wordcount`, confirming the run-to-run latency variance noted above; timing
  alone is not a reliable lever, aggressive injection plus a fast-enough draw of that variance
  is what got this through).
- First QA verdict (iteration=1): **genuinely FAILED** — caused by the injected corruption,
  not a stub pass. `code_fixer_node` entered for real.
- Second QA verdict (iteration=2): **still FAILED** — the one fix round did not fully resolve
  the injected corruption's downstream effects.
- `max_iterations=2` forced exit to `output_node`/`memory_node` regardless (per
  `route_after_qa`) — pipeline finished **success, exit 0, 3314s** (under the 3600s ceiling).
- Node coverage confirmed directly from the trace: `ba, sa, architect, file_generator,
  test_writer, reflect, qa, code_fixer, output, memory` — every node in one trace.
- Re-verified the injection at the trace level again: SA's real output was 1854 chars,
  Architect received exactly the first 463 (ratio 0.2497, matches configured 0.25),
  exact deterministic prefix match, zero truncation markers near SA's own output span (one
  false-positive during the marker scan turned out to be an unrelated code_fixer-authored
  before/after code-diff example, not a marker near the injected content).

**Caveat**: this is a *forced-completion* positive-fix, not a *QA-clean* positive-fix — the
second QA check still failed; `max_iterations=2` simply stopped the loop and let the pipeline
finish with imperfect code.

## Final Corpus v1 label taxonomy (14 traces)

Post-review correction: the original 9-trace `code_fixer_loop_truncated` bucket conflated two
different failure mechanisms — split per the controller's review, since collapsing them would
teach Week 3's D1 (loop detector) to flag slow single-pass generation as if it were repeated
qa→fix cycling.

- **7 × `code_fixer_loop_truncated`** (main batch, `max_iterations=5`): `bookmarks`,
  `wordcount`, `mdsite`, `urlshort`, `kanban`, `expense`, `jobqueue`. Genuine loop material —
  timeout happened *inside* the qa→code_fixer→reflect loop across multiple rounds.
- **2 × `startup_timeout_truncated`** (backfill attempt, `max_iterations=2`):
  `week2-fix-1-bookmarks`, `week2-fix-2-wordcount`. Timeout happened in the *initial* phase
  (before/at the first QA verdict) — `code_fixer_node` was barely touched, this is slow-startup
  material, not loop material. Reclassified out of the loop bucket for exactly this reason.
- **2 × `stub_qa_pass`** (`todo`, `recipe`) — not clean baselines; QA never ran for real.
- **1 × `hard_error`** (`tictactoe`) — network connection error pre-QA.
- **1 × `injected_defect_absorbed_stub_qa`**, marked **`negative_control: true`**
  (`todo`+truncate_sa:0.4) — injection mechanism fired and is trace-verified sound, but had
  zero causal effect on the outcome (stub-QA routing never inspected the corrupted content).
  For Week 3 D2: this trace must NOT be flagged as a real corruption-caused failure — a
  detector reporting "no observable failure" here is correct despite the known injection.
- **1 × `positive_fix_injected`** (`wordcount`+truncate_sa:0.25) — the one genuine
  entered-and-exited-`code_fixer_node` trace within budget.

No genuine *QA-clean* real-QA-stack pass exists in this corpus; that remains a documented
gap, not pursued further per the controller's stop condition.
