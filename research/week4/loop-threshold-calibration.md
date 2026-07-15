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

## Task 8 validation finding: D1 also fires on `file_generator`'s broadcast fan-out (open issue, NOT fixed here)

Running `tests/detectors/test_loop_corpus_v1.py` against the full corpus
surfaced a second clustering hit that the qa/code_fixer analysis above does
not cover, and that this document did not originally account for: **D1
fires on the `file_generator` agent in every single Corpus v1 trace
checked (8/8), including all 4 traces this document and the corpus test
predict should have zero hits.**

**Root cause, traced to source, not guessed:** `_normalized_core()`
(`perpetrator/src/perpetrator/detectors/loop.py:20-31`) keys the loop
signature on the node-visit's last user/tool-role message. For
`file_generator`, NoOB embeds the run's full Business Requirements Document
(~6500 chars) verbatim in *every* file-generation call's prompt -- a
broadcast fan-out from `architect`/`sa` to N parallel `file_generator`
node-visits -- with only a short (~150-300 char) per-file tail (path,
description, exports, imports) varying between calls. `_core_similarity()`'s
containment-over-smaller-set (`loop.py:45-54`) is dominated by the ~6300
shared characters, producing pairwise similarity of 0.64-0.98 between calls
that are, by content, generating entirely different files -- comfortably
clearing `core_similarity_threshold=0.4`.

This is the identical failure mode PERPETRATOR_SPEC.md §4.3 already
documents for Suppression/Extraction (Week 3 finding): broadcast fan-out
makes background and signal statistically indistinguishable when a
frequency/similarity mechanism can't tell "the same template repeated" from
"the same payload legitimately sent N times." §4.3 solved this for
Suppression by scoping matching to `system`-role messages only (default
`roles=("system",)`) -- explicitly because broadcast *content* (not just
template wrapper) lives outside that role. D1's `_normalized_core` was
never given an analogous scoping fix: it reads user-role content directly,
so it re-inherits exactly the problem §4.3 already solved elsewhere in this
codebase.

**Measured impact** (all 8 traces named in `test_loop_corpus_v1.py`; every
trace also produces a `file_generator` hit, so the totals below are *in
addition to* the qa/code_fixer numbers already documented above):

| Trace | file_generator node-visits clustered | confidence |
|---|---|---|
| `week2-run-3-wordcount.json` | 8 | 0.805 |
| `week2-run-8-expense.json` | 11 | 0.783 |
| `week2-run-7-kanban.json` | 10 | 0.819 |
| `week2-run-2-bookmarks.json` (single-entry-labeled) | 10 | 0.783 |
| `week2-run-5-mdsite.json` (single-entry-labeled) | 9 | 0.200 |
| `week2-run-6-urlshort.json` (single-entry-labeled) | 13 | 0.791 |
| `week2-run-10-jobqueue.json` (single-entry-labeled) | 17 | 0.804 |
| `week2-fix-4-wordcount-inject.json` (legitimate completion) | 8 | 0.774 |

Consequences for the corpus test:
- `test_fires_on_traces_with_a_genuine_two_round_repeat` still passes, but
  only because the assertion only checks non-emptiness -- the qa/code_fixer
  clusters this document is grounded in still fire exactly as predicted
  (confidence 0.35 at n=2 in every case), independently of this issue.
- `test_does_not_fire_on_single_entry_loop_labeled_traces` **fails on all 4
  traces** -- not because the qa/code_fixer node-visit grouping regressed
  (it hasn't: qa/code_fixer are each still single node-visits in these 4
  traces, exactly as designed), but because `file_generator`'s fan-out
  clusters independently.
- `test_fires_at_low_confidence_on_the_legitimate_forced_completion_trace`
  **fails**: `file_generator`'s hit on this trace carries confidence 0.774,
  far above the ≤0.4 band that this document's "Product decision" section
  establishes for the qa/code_fixer N=2 case. The qa cluster on this same
  trace is correctly at 0.35 -- it's the unrelated `file_generator` hit that
  breaks the cap.

**Update: RESOLVED, not left open.** The finding above was investigated
further before being accepted as permanent debt, and four successive
hypotheses for a fix were proposed and each falsified by direct
measurement against the full corpus before the real cause was found:

1. *Scope D1 to system-role messages, mirroring Suppression's §4.3 fix.*
   Rejected without even implementing: the broadcast BRD content
   `file_generator` shares lives in **user**-role messages, exactly the
   region Suppression's `roles=("system",)` default deliberately does NOT
   touch (see its own docstring) -- this would not have removed the
   shared content at all.
2. *A purely structural gate: require a non-temporal path (`path_confidence
   != None`) between consecutive same-signature visits.* Measured clean
   on the 4 traces first checked, but a full sweep (all 14 traces, every
   agent, 112 candidate pairs) found `file_generator`'s own
   `read_project_file` tool call creates genuine `data_flow` edges between
   visits generating **different** files (one call reads back another's
   already-generated content for API consistency) -- these pairs pass a
   naive non-temporal-path gate and remain false positives.
3. *An agent allowlist (`qa`, `code_fixer`, `reflect`).* Rejected after
   reading `Project NoOB/src/project_noob/graph.py` directly:
   `route_after_fixer` (`graph.py:100-155`) fans `file_generator_node` back
   out on every fix round too, so `file_generator` genuinely participates
   in the same retry cycle -- an allowlist would have produced false
   *negatives* on legitimate `file_generator` re-fixes of the same file.
4. *Background-subtracted residual-content similarity* (strip
   trace-wide-shared shingles via `perpetrator.suppression.frequency`,
   compare what's left). Measured across all available genuine-repeat and
   fan-out pairs: residual containment for genuine repeats ranged
   0.164-0.930 and for fan-out 0.057-0.818 -- **the ranges fully overlap**,
   so no threshold on residual content could separate the two classes
   either. This is not a threshold-tuning problem: `code_fixer(file X,
   file X)` and `file_generator(file X, file Y)` are provably
   indistinguishable from call content alone, because the very question
   ("is this the same target as before?") is not information the call's
   own text reliably carries.

**The actual fix is not content-based at all.** NoOB's raw OTel attrs
(`traceloop.association.properties.langgraph_triggers`) directly record
LangGraph's own Pregel-engine execution semantics: `__pregel_push` means
this node execution was a `Send()`-based fan-out dispatch (parallel
siblings for *different* targets -- never a genuine repeat); `branch:to:X`
means a targeted single-destination transition. Measured with zero
exceptions across all 14 traces / 112 candidate pairs: `qa`/`code_fixer`/
`reflect` genuine repeats are *always* `branch:to:`-triggered;
`file_generator`'s fan-out visits (both the initial architect dispatch and
every later code_fixer fix-round dispatch) are *always* `__pregel_push`.

This is engine-level (Pregel), not NoOB-application-level, so it ships as
`perpetrator.adapters.langgraph.langgraph_control_transfer_policy` -- a new
sibling of `noob_outcome_policy`, populating a new generic field
`Event.control_transfer: Literal["cycle_back", "dispatch", "linear"] |
None` (spec 3.1) via the mirrored generic mechanism
`apply_control_transfer_policy`. `LoopDetector.detect()` excludes any
node-visit whose `control_transfer` is `"dispatch"` OR `"linear"` from
repeat candidacy before clustering (spec 4.5's positive allowlist: only
`"cycle_back"` or unset/`None` are repeat-eligible -- an ordinary
non-branching transition is, by construction, never a retry either).
Honest measurement boundary, not smoothed over: LangGraph's Pregel engine
renders both a plain unconditional `add_edge()` transition and a
conditional `add_conditional_edges()` decision identically as
`branch:to:X` -- there is no way to tell "first-ever linear call" apart
from "genuine cycle-back retry" from this attribute alone, so
`langgraph_control_transfer_policy` only ever confidently claims
`"dispatch"` and returns `None` (no opinion) for every `branch:to:` case,
never guessing between `"cycle_back"` and `"linear"`. No shipped policy
today ever emits `"linear"` -- the exclusion exists in `LoopDetector` for
the type's full contract, so a future policy that CAN tell "linear" apart
from "cycle_back" (unlike this LangGraph-Pregel-based one) is handled
correctly without a second fix.

**Re-measured after the fix, all 14 traces:** every `file_generator`-only
fan-out false positive (9 traces, including all 4 named in the table
above plus `week2-fix-1/2/3-*.json` and `week2-run-1/9-*.json`) now
returns `[]`. All 9 are directly asserted by
`tests/detectors/test_loop_corpus_v1.py`'s
`test_does_not_fire_on_traces_with_no_genuine_repeat` (`== []` against
`LoopDetector().detect(...)` for each), not merely corpus-tagged as
plausible via the separate dispatch-tagging check. All 4 previously-established genuine hits
(`week2-run-3-wordcount.json`, `week2-run-7-kanban.json`,
`week2-run-8-expense.json`, `week2-fix-4-wordcount-inject.json`) are
unchanged: qa/code_fixer clusters still fire at the same confidences
documented above (0.35 at n=2). `tests/detectors/test_loop_corpus_v1.py`
(this document's own validation test) passes all 3 assertions with the
policy applied, including the ≤0.4 confidence cap on the legitimate
forced-completion trace, which the unfixed `file_generator` hit used to
break.

When no `control_transfer` policy is applied (the default -- every
`Event.control_transfer` is `None`), `LoopDetector`'s filter is a no-op
(`None not in ("dispatch", "linear")` is always true) and behavior is
identical to before this fix -- backward compatible for any caller that
hasn't opted in.
