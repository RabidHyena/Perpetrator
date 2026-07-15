# D2 ContextCorruptionDetector -- findings against Corpus v1 (Week 4)

## Two original design blockers, both resolved before Task 9 started

**1. Extraction's default threshold drops the spec's own flagship demo scenario.**
Measured directly: `sa->architect` in `week2-fix-4-wordcount-inject.json`
(real `FAULT_INJECT=truncate_sa:0.25`) scores a 0.283 block-match fraction
under `match_text` -- below `extract_handoffs`'s default
`text_similarity_threshold=0.5`, so the default call returns **no `Handoff`
at all** for this pair. Resolved by having `ContextCorruptionDetector` run
its own internal `extract_handoffs(events, text_similarity_threshold=0.15)`
pass (`weak_match_threshold`), kept fully separate from Week 3's shipped
default and measured precision/recall baseline
(`research/week3/extraction-baseline.md`).

**2. `Event.status` alone gives D2 no real corpus coverage.**
QA pass/fail is business-logic content inside a message payload, not
`schema_v1`'s `status` field -- every event in Corpus v1, including the real
QA failure this trace causes, shows `status=="ok"`. Resolved by adding
`Event.outcome` (spec 3.1 amendment) plus an explicit, pluggable adapter
layer (`perpetrator.adapters`) -- `noob_outcome_policy` is validated
zero-FP/FN against all 14 Corpus v1 traces (Task 3,
`tests/adapters/test_noob_policy_corpus_v1.py`). D2 checks
`status != "ok" or outcome == "failure"` and never computes `outcome`
itself -- only a caller applying the policy explicitly populates it.

## The broadcast-fan-out category error found during Task 9's own validation, and its fix

Running D2 against the corpus (with real, default-threshold `extract_handoffs`
providing graph connectivity, per this task's design) surfaced a category
error in `match_structured`: for a `Send()`-dispatched broadcast -- one
source event (e.g. `architect`) whose structured output is a list, fanned
out to N parallel `file_generator` recipients -- `match_structured` compared
the source's **entire** structured output against each individual
recipient's own addressed slice. Every recipient *other* than the one whose
own file this call was actually about scored as "lost" content, which is not
real information loss -- it is a category error: the recipient was never
supposed to receive those other list entries in the first place.

**Fix:** `Event.dispatch_index` (spec-mirrored sibling of `control_transfer`,
populated via `apply_dispatch_index_policy` /
`langgraph_dispatch_index_policy`, reading LangGraph's own
`langgraph_path` Pregel attribute -- same adapter pattern as
`noob_outcome_policy`/`langgraph_control_transfer_policy`) plus a new
`recipient_index` parameter on `match_structured` that, when known, scopes
the loss denominator to the ONE list entry actually addressed to that
specific recipient, instead of the source's full broadcast payload.

**Verified not to have moved Week 3's baseline:** `extraction-baseline.md`'s
precision/recall (`TP=9 FP=0 FN=1`, precision=1.000, recall=0.900) is a
binary presence/absence check over `extract_handoffs`'s default call, not
confidence-sensitive to `recipient_index` (which only narrows the loss
computation on an already-matched pair) -- re-run and confirmed
byte-identical after the fix.

## What remains, tracked as debt, not smoothed over

Even after the dispatch fix, D2 reports **32 raw hypotheses** on
`week2-fix-4-wordcount-inject.json` (the killer-demo trace, with all three
currently-available adapter policies applied together: `noob_outcome_policy`,
`langgraph_control_transfer_policy`, `langgraph_dispatch_index_policy`).
Of those 32:

- **Exactly 2** are the genuine injected-corruption hit: `chain[0]` is the
  `sa` event that emitted the truncated output, confidence **0.2** (within
  the `[0.15, 0.3]` band this task asserts on) -- this is `sa`'s truncated
  output reaching `architect`, then a path from there to the real QA
  failure.
- **The other 30** are real, honestly-computed hypotheses about OTHER,
  mostly legitimate, lossy handoffs elsewhere in the same trace -- not a
  repeat of the broadcast-fan-out bug just fixed above, but a *different*
  category of noise the dispatch fix doesn't address: non-dispatch
  (linear/cycle_back) pairs whose own loss measurement is separately
  imprecise at `weak_match_threshold=0.15`. Grouped by (source agent,
  destination agent), the 32 hypotheses break down as: `architect ->
  file_generator` (5), `sa -> file_generator` (5), `reflect ->
  file_generator` (5), `sa -> architect` (3, of which 2 are the genuine
  hit above and 1 is a separate, unrelated sa->architect pair at a
  different confidence), `qa -> code_fixer` (3), `reflect -> code_fixer`
  (3), `qa -> file_generator` (3), `architect -> test_writer` (2),
  `file_generator -> test_writer` (1), `architect -> reflect` (1),
  `reflect -> qa` (1). These include genuine partial-loss cases (e.g.
  `architect`'s own residual partial-broadcast-context loss to
  `file_generator` -- real partial loss, not a bug) alongside handoffs
  whose downstream "failure" reachability is real but unrelated to the
  injected fault.

**Collapsing this down to a small, reportable set requires Task 11's
Jaccard-based hypothesis-merge layer, which does not exist in this
codebase yet.** Asserting "all 32 hypotheses land in the low-confidence
band" (the plan's original Task 10 draft) would be false, given this
measurement -- the confidences observed range from 0.2 up to 0.725, and
most of the 30 non-genuine hypotheses sit well above the `[0.15, 0.3]`
band the genuine hit occupies. This is recorded here as debt for Task 11
to address, the same way `loop-threshold-calibration.md`'s "Task 8
validation finding" and the plan's own "Point 5" track open gaps rather
than smoothing them into a passing-but-dishonest assertion.

## `shortest_path`'s confidence-blindness, found on final whole-branch review -- tracked as Week 5 debt, not fixed here

`detect()` locates the corruption-to-failure chain with
`nx.shortest_path(graph.graph, h.to_event_id, failure.id)`, then runs
`path_confidence()` over that ONE path (Task 4's function, spec 3.3).
`shortest_path` picks the path with the fewest hops -- it has no idea
`path_confidence` even exists, let alone which edges compose it. When the
causal graph offers more than one route from the corrupted handoff's
target to the downstream failure, whichever route happens to be shortest
is the one D2 evaluates, even if a longer, more substantiable route also
exists.

Two concrete failure modes follow from this:

- **False negative via an all-temporal shortest path.** If the fewest-hops
  route between `h.to_event_id` and `failure.id` happens to consist
  entirely of temporal edges while a longer structural/`data_flow` path
  also connects the two, `path_confidence` returns `None` for the
  (shortest) path actually tested, and `detect()` discards the hypothesis
  outright (the `continue` at the `chain_confidence is None` check) --
  even though a real, confident causal path exists one or two hops longer.
  A genuine hit silently disappears.
- **Understated confidence via a weak-but-shortest mixed path.** If the
  shortest path is mixed (some structural/data_flow edges, some temporal)
  but its own weakest edge is worse than an alternative, longer path's
  weakest edge, `confidence = min(MAX_CORRUPTION_CONFIDENCE, h.confidence,
  chain_confidence)` bottlenecks on the shortest path's own minimum --
  understating the hypothesis's true confidence relative to what a
  stronger alternative route would have supported.

**This is latent today, not live.** All current corpus tests pass
(`test_context_corruption_corpus_v1.py`'s negative control and killer-demo
assertions both hold), and on `week2-fix-4-wordcount-inject.json` --  the
killer-demo trace -- the shortest path from `sa`'s corrupted handoff target
to the real QA failure happens to coincide with the substantiable one, so
`chain[0]`'s hit still fires at confidence 0.2 as measured above. Nothing
observed in Corpus v1 currently exercises a graph shape where the shortest
and the most-confident path diverge.

**Recommended direction, deferred to Week 5:** select the path that
maximizes `path_confidence` among the candidate paths from
`h.to_event_id` to `failure.id`, rather than the arbitrary shortest one --
or, at minimum, prefer any non-temporal path over a temporal-only one when
both exist, before falling back to shortest-path as a tiebreak. This is
explicitly Week 5 debt, bundled with the existing 32-raw-hypotheses /
2-genuine noise-reduction work above (both are D2 precision cleanup,
not correctness bugs) -- not something to fix silently now. Per the final
whole-branch reviewer's own recommendation, `context_corruption.py`'s
`detect()` is left as-is pending Corpus v2 data that can actually exercise
and validate a path-selection change.

## Consequence for the two calibration traces, stated plainly

- `week2-fix-3-todo-inject.json` (negative control): `ContextCorruptionDetector`
  fires **0** hypotheses -- correct, unaffected by anything above.
  `noob_outcome_policy` finds no failure-report call anywhere in this trace
  (the stub-QA path never reads the corrupted content), so there is no
  downstream failure signal to chain to.
- `week2-fix-4-wordcount-inject.json` (killer-demo trace): D2's raw output
  (32 hypotheses, unmerged) correctly **contains** the genuine
  low-confidence hit -- `chain[0]` from the `sa` event, confidence 0.2 --
  among the currently-unmerged noise documented above. The detector is not
  wrong; its output is not yet precise, and that imprecision is measured
  and named rather than hidden behind a loosened assertion.

## What was deliberately NOT done

D2 does not parse NoOB's QA-verdict JSON content directly. `noob_outcome_policy`
matches a fixed system-prompt marker (`"DID NOT pass"`) that only ever
appears on the failure-report call itself -- it never inspects or parses
the verdict's own JSON body, so it is unaffected by
`research/week3/extraction-baseline.md`'s malformed-JSON case. It is still
an explicit, narrow, NoOB-specific string match, which is exactly why it
lives in `perpetrator.adapters.noob` and is applied only when a caller opts
in -- never inside `perpetrator.ingest` or any detector.

## Final resolution: D2 redefined as a deterministic candidate generator

This section does not supersede anything above -- it records what was
learned by taking the "32 raw, 2 genuine, tracked as Task 11 debt" state
documented above and asking directly: can any deterministic signal already
available to D2 rank or filter the genuine hit above the noise? Five
separate discriminators were each measured against
`week2-fix-4-wordcount-inject.json` (the killer-demo trace) and each was
falsified in turn.

**1. Distance (hop-count from handoff to failure).** The genuine hit's
causal distance ranges over `(2,2,2,2,2,2,3,4)` hops across its recurring
instances; the noise's distances range over `(1..6)`. The ranges fully
overlap -- no threshold or percentile on hop-count separates genuine from
noise.

**2. Path type (fraction of the corruption->failure path composed of
temporal edges).** 17 of the 24 noisy pairs route entirely through
`data_flow` edges (an honest broadcast-fanout pattern, not a coincidence
specific to this trace) -- the same edge composition the genuine hit's
path exhibits. A filter that discards temporal-only paths (already applied
inside `detect()` via `path_confidence`, spec 3.3) does not touch this:
among paths that already pass that filter, "how much of the surviving path
is temporal" removes more genuine instances than noise.

**3. Merge (Jaccard-based hypothesis merge, spec 4.6) + ranking by
confidence.** Running the real `merge_hypotheses` (Task 11/4.6) over D2's
32 raw hypotheses and then ranking merged groups by confidence does not
put the killer-demo's genuine corruption in the top 3 -- part of the
genuine signal merges with noise during Jaccard dedup, diluting its
attribution back to the `sa` source event.

**4. Ranking by `fraction_transferred` (severity of loss).** 6 of the 24
noisy pairs show a LARGER fraction lost than the real injection's `0.283`
-- ranking candidates by "how much was lost" surfaces false positives
above the genuine hit, not below it.

**5. Baseline-relative anomaly detection (median + MAD per agent-pair
type, leave-one-out against the rest of the corpus).** This looked like a
clean discriminator on a spot-check of 3 pair types, but a full run across
all 32 agent-pair types and 14 traces exposed degenerate distributions
(median = 1.0, MAD ~= 0.01 for most pair types) that cause the method to
flag up to 16 false "anomalies" per trace -- including **3 false positives
within `sa->architect`'s own healthy-trace instances**, the exact pair
type the genuine corruption belongs to. This is a property of the data
(small per-type sample size, skewed distribution shape at Corpus v1's
scale), not of a poorly chosen `k` -- no threshold adjustment rescues it.

**Conclusion, not capitulation.** D1 (`LoopDetector`) is fully
deterministic: a repeated signature either has a real causal transition
behind it or it doesn't -- there is no semantic judgment call in between.
D2 is inherently different in nature, not merely harder: determining what
content was actually *addressed* to a given recipient, and whether losing
it *mattered* to the downstream failure, requires either (a) application
semantics -- knowledge of what the specific downstream step actually
needed -- or (b) a reliable historical baseline to compare against, which
does not exist yet at Corpus v1's scale (signal 5 above is exactly this
path, and it failed for lack of N, not for lack of a good statistic).
These are two genuinely different problem natures -- D1's is deterministic,
D2's is inherently relative/semantic -- not a gap in this week's
engineering that a sixth signal would close.

**What D2 now deterministically guarantees:** the candidate set is
narrowed to lossy handoffs that causally reach a downstream failure --
not "the whole trace" -- and when no downstream failure exists, the
candidate set is empty (the negative control's guarantee, unaffected by
any of the above). **What D2 explicitly does NOT guarantee:** that the
top-ranked candidate, or the lowest-confidence candidate, or any single
candidate picked by a deterministic rule, is the actual cause. Task 10's
test now asserts candidacy (the genuine corruption is present in the
returned set) rather than a confidence-band verdict, because the five
signals above show the latter cannot be honestly claimed with the current
architecture.

**Future resolution paths, not attempted here:**
- The intended resolution is the `--deep` LLM-judge feature (spec 3.3):
  semantic judgment over the candidate set is exactly the kind of task a
  judge model is suited for, and exactly the kind this deterministic layer
  should not attempt.
- A second, independent path is real historical-baseline infrastructure
  (spec 4.8/6, v0.4, ClickHouse-backed): signal 5 above failed specifically
  because Corpus v1's per-agent-pair sample sizes are too small to produce
  a non-degenerate baseline distribution. If Corpus v2's larger sample
  stabilizes those distributions, baseline-relative anomaly detection may
  become viable where it currently is not -- this is a possible future
  path, not a promise, since it depends on data that does not exist yet.
