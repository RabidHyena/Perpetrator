# Fix — D2's `_find_downstream_failure` cannot recognize "recipient IS the failure"

**Discovered during:** Task 3.7's live judge probe, which found D2 (`ContextCorruptionDetector`) producing 0 corruption candidates on the addressed-injection substrate's trace — even though the genuinely lossy `researcher->checker` handoff (fraction=0.951, 1 lost span, already validated in Task 3.2/3.3) exists in the graph.

## Gap 1 — `_find_downstream_failure` only looks at strict descendants

`perpetrator/src/perpetrator/detectors/context_corruption.py`'s `_find_downstream_failure` computed `nx.descendants(graph, from_event_id)` and searched only that set for a failing `Event`. `nx.descendants` never includes the start node itself. D2's whole design assumed "corruption reaches a recipient, then something LATER fails" — but on the addressed-injection substrate the lossy handoff's recipient (the checker) is itself the failing event: it receives corrupted context and fails on it directly, no further hop. Called as `_find_downstream_failure(graph, h.to_event_id)` where `h.to_event_id` is itself a failure, the function returned `None`, so D2 found zero candidates for this shape.

**Why 5 weeks of Corpus v1 never caught it:** every candidate D2 has ever found on Corpus v1 has a distinct, *later* failure node downstream of the handoff's recipient — the corruption source's recipient is never itself the point of failure. This exact boundary case (recipient == failure) was never exercised by Corpus v1's own topology; it only surfaced once Task 3.1 fed the engine a differently-shaped trace (the addressed-injection substrate). This is the third instance this week of the same pattern — a real gap in shared detector logic, dormant because Corpus v1's own data never took that code path (the first two: `match_structured`'s escape-mismatch, commit `38d6588`; `match_text`'s escape-mismatch, commit `8dfef5b`).

## Gap 2 — found by measuring the naive fix's radius before applying it

The naive fix considered was: change `_find_downstream_failure` to consider `{from_event_id} | nx.descendants(...)`, and leave everything else unchanged. This was **measured, not assumed**, against all 14 Corpus v1 traces before being applied anywhere, and the measurement surfaced a real regression:

- `introduced=0` beyond the self-inclusion case — as expected.
- **22 existing candidates would disappear** across 9 of 14 traces (see the corpus-wide measurement below for the full corrected list — a more precise re-derivation than the diagnosis-phase estimate, see "Independent verification" below).

Root cause (confirmed directly on `week2-fix-2-wordcount.json`, pair `('abd9e4b3a721231b', '05a7d8f5d4eafaa9')`):

- `05a7d8f5d4eafaa9` (a `qa` event) has `outcome=failure` — it is itself a valid failure — and it also has a genuine, distinct downstream `code_fixer` failure later in the trace.
- **OLD** `_find_downstream_failure` (pre-fix, current baseline): finds only the later `code_fixer` failure (later `t_start`), giving a real multi-edge path and a valid `path_confidence`. Counted as a candidate.
- **NAIVE fix** `_find_downstream_failure`: now also considers `05a7d8f5d4eafaa9` itself as a candidate failure. Since its own `t_start` is *earlier* than the downstream `code_fixer` failure, `min(failures, key=t_start)` picks it — the tie-break correctly recognizes the self-failure as the earliest failure, exactly as it should. But the resulting path is `nx.shortest_path(graph, to_event_id, to_event_id) == [to_event_id]` — a single-node, zero-edge path.
- `path_confidence(graph, path)` (`perpetrator/src/perpetrator/graph/builder.py`) explicitly returns `None` for `len(path) < 2` — correct for its own contract (a min-over-**edges** function has nothing to take a min over with zero edges). This is not a bug in `path_confidence` — the caller was now constructing a degenerate input shape `path_confidence` was never meant to receive.
- The `chain_confidence is None: continue` branch (meant for temporal-only paths asserting "no causal claim", spec 3.3) now also silently swallowed this case — dropping a candidate that should have the **strongest** possible confidence (a direct, zero-hop, corruption-to-failure link), not the weakest. The logic was inverted.

## The fix (both gaps, one change)

**Part 1** — `_find_downstream_failure` becomes self-inclusive:

```python
def _find_downstream_failure(graph: CausalGraph, from_event_id: str) -> Event | None:
    if from_event_id not in graph.graph:
        return None
    candidates = {from_event_id} | nx.descendants(graph.graph, from_event_id)
    failures = [graph.events_by_id[node_id] for node_id in candidates if _is_failure(graph.events_by_id[node_id])]
    if not failures:
        return None
    return min(failures, key=lambda e: e.t_start)
```

**Part 2** — `ContextCorruptionDetector.detect()` special-cases the trivial (recipient-is-failure) path so it never reaches `path_confidence`:

```python
path = nx.shortest_path(graph.graph, h.to_event_id, failure.id)
if failure.id == h.to_event_id:
    # zero hops, the strongest possible causal link
    chain_confidence = MAX_CORRUPTION_CONFIDENCE
else:
    chain_confidence = path_confidence(graph, path)
    if chain_confidence is None:
        continue
```

`confidence = min(MAX_CORRUPTION_CONFIDENCE, h.confidence, chain_confidence)` with `chain_confidence = MAX_CORRUPTION_CONFIDENCE` reduces exactly to `min(MAX_CORRUPTION_CONFIDENCE, h.confidence)` — the self-case is a degenerate case of the existing formula, not a separate one.

`path_confidence` itself (`perpetrator/src/perpetrator/graph/builder.py`) was **not touched** — its `len(path) < 2: return None` behavior is correct and is used unmodified by both D1 (`LoopDetector`) and D2.

## TDD evidence

Three tests added to `perpetrator/tests/detectors/test_context_corruption.py`:

1. `test_d2_fires_when_handoff_recipient_is_itself_the_failure` — simplest self-case, no further downstream hop at all. **RED before the fix:** `0 == 1` (no hypothesis produced). **GREEN after.**
2. `test_d2_self_failure_at_earlier_timestamp_wins_over_later_distinct_downstream_failure` — reconstructs the exact regression shape: recipient is a failure at an *earlier* `t_start`, AND a distinct genuine failure exists further downstream at a *later* `t_start` (mirrors `week2-fix-2-wordcount.json`'s `qa`/`code_fixer` shape). **RED before the fix:** chain routed to the wrong (downstream) failure — `['a', 'b', 'c'] == ['a', 'b']` failed. **GREEN after** — the self-failure wins the tie-break and the chain routes to it (length 2), not the later downstream node.
3. `test_d2_multi_hop_only_case_still_uses_path_confidence_unchanged` — regression guard for the pre-existing, only-previously-supported shape (recipient not itself a failure, only a later distinct descendant is). Passed both before and after the fix, by design — it certifies the fix didn't touch this path.

Full suite before the fix's new tests: 156 passed, 1 skipped (baseline, matches the brief). With the 3 new tests added and RED confirmed, then the fix applied: **159 passed, 1 skipped** (156 + 3 = 159, all green, no other regressions).

## Corpus-wide radius measurement — independently reproduced

Reproduced from scratch (own script, not `research/week5/measure_candidacy_extension.py` — the mechanism under test is `_find_downstream_failure`/confidence routing, not the candidacy predicate) against all 14 Corpus v1 traces, comparing three states built from the exact same production pipeline (`apply_outcome_policy` + `apply_transfer_policy` + `build_graph` + `extract_handoffs`):

- **OLD** — today's committed baseline (`_find_downstream_failure` strict-descendants-only, no self-case bypass).
- **NAIVE** — Part 1 only (self-inclusive `_find_downstream_failure`), no Part 2 (confidence still always routed through `path_confidence`) — the deliberately-broken intermediate state whose radius the brief's diagnosis measured.
- **NEW** — both parts together (this fix, as committed).

### (A) OLD-baseline pairs that disappear under the NAIVE (part-1-only) fix, and their confidence under the FULL fix

This independently reproduces the diagnosed "22" exactly — same count, and the first row is the exact pair cited in the diagnosis.

| Trace | Pair (from -> to) | OLD confidence | NEW confidence (full fix) | Changed? |
|---|---|---|---|---|
| week2-fix-2-wordcount.json | `abd9e4b3a721231b` -> `05a7d8f5d4eafaa9` | 0.6800 | 0.6800 | no |
| week2-fix-2-wordcount.json | `c414bb0465a81a81` -> `05a7d8f5d4eafaa9` | 0.6500 | 0.6500 | no |
| week2-fix-4-wordcount-inject.json | `d31482d23a48cc57` -> `fdbd0888ebc1fa7e` | 0.2000 | 0.5865 | yes |
| week2-fix-4-wordcount-inject.json | `f23f70e6067818c7` -> `fdbd0888ebc1fa7e` | 0.2000 | 0.7250 | yes |
| week2-run-10-jobqueue.json | `84a7281778e53cd5` -> `48ce765cb2f52c9b` | 0.2000 | 0.3894 | yes |
| week2-run-2-bookmarks.json | `7498e00e3bd638db` -> `dc5dd7e65b12319e` | 0.5750 | 0.5750 | no |
| week2-run-2-bookmarks.json | `c36d9f53cef3f4f0` -> `dc5dd7e65b12319e` | 0.8900 | 0.8900 | no |
| week2-run-3-wordcount.json | `2ac5c8f842f9d090` -> `86fe8d6b065c28b6` | 0.7197 | 0.7197 | no |
| week2-run-3-wordcount.json | `becef80b5a2be577` -> `86fe8d6b065c28b6` | 0.8375 | 0.8375 | no |
| week2-run-3-wordcount.json | `d4cf8f11c948965e` -> `9758f321607645a1` | 0.2000 | 0.3850 | yes |
| week2-run-3-wordcount.json | `e577f50aece35e53` -> `86fe8d6b065c28b6` | 0.6500 | 0.6500 | no |
| week2-run-3-wordcount.json | `eb133c1ddc2ecca2` -> `86fe8d6b065c28b6` | 0.5900 | 0.5900 | no |
| week2-run-3-wordcount.json | `fe2bf4f7a1854dd1` -> `9758f321607645a1` | 0.2000 | 0.7700 | yes |
| week2-run-5-mdsite.json | `c1fd09d948453753` -> `c05b4f69157debed` | 0.2000 | 0.6500 | yes |
| week2-run-5-mdsite.json | `fcc7a0d3b93d1771` -> `c05b4f69157debed` | 0.2000 | 0.6500 | yes |
| week2-run-6-urlshort.json | `b306ebcd6c71d4a0` -> `a8d15c5c29b74109` | 0.2000 | 0.8462 | yes |
| week2-run-6-urlshort.json | `cd6e1bebcca53326` -> `a8d15c5c29b74109` | 0.2000 | 0.5900 | yes |
| week2-run-7-kanban.json | `12150be7f3f355d7` -> `df8d2d59cd1cbab4` | 0.2000 | 0.4143 | yes |
| week2-run-7-kanban.json | `6f25753343c50ecf` -> `df8d2d59cd1cbab4` | 0.2000 | 0.7500 | yes |
| week2-run-8-expense.json | `1354f5a36796ff14` -> `94def9a7d2ce4a91` | 0.6929 | 0.6929 | no |
| week2-run-8-expense.json | `8e5069085f3941eb` -> `15452b88a8c7c90f` | 0.6500 | 0.9000 | yes |
| week2-run-8-expense.json | `f2df2fe29b175c3e` -> `94def9a7d2ce4a91` | 0.7250 | 0.8938 | yes |

**Result: 22/22 restored, 0 missing.** Confidence is unchanged where the OLD downstream-path route happened to already equal `MAX_CORRUPTION_CONFIDENCE`-capped `h.confidence` numerically (9 of 22); it changes where the previous multi-edge `path_confidence` bottleneck (frequently the `TEMPORAL_CONFIDENCE=0.2` floor) differed from the self-case's direct `h.confidence` (13 of 22) — in every changed case the new value reflects the handoff's own, uncompromised confidence rather than an unrelated intermediate edge's confidence, consistent with the fix's stated rationale ("the strongest possible causal link").

### (B) OLD-baseline pairs lost under the full (both-parts) fix

**0.** Every raw pair the OLD baseline found is still found by the fixed code — confirmed by direct set comparison across all 14 traces (`old_pairs - new_pairs == {}` everywhere).

### (C) Pairs introduced by the full fix relative to the OLD baseline

**56**, across 10 of 14 traces. These are *not* part of the 22. **Correction (caught by independent review, not the original measurement):** the mechanism is not uniformly "recipient had no downstream failure at all under OLD" — for roughly a third of the 56, `_find_downstream_failure` under OLD code *did* find a failure (a different, later, sibling/temporal-adjacent event), but `detect()` never surfaced a hypothesis for it because the only path from the recipient to that failure was temporal-only, and `path_confidence` correctly returns `None` for a temporal-only path (spec 3.3: temporal edges never form a chain by themselves) — so it was silently dropped via the existing `continue`, same as any other temporal-only case, unrelated to this fix. For the remaining recipients, OLD genuinely found no failure at all (the original claim, accurate for that subset). In both cases the outcome under NEW code is identical: the recipient's own `t_start` wins `min(key=t_start)` regardless of what else `_find_downstream_failure` would have returned, so the self-case fires correctly and uniformly across all 56 — the fix's behavior is unaffected by which of the two pre-existing reasons applied. Every one of the 56 was independently verified (twice — once by the implementer, once independently by review, both from-scratch) to have `len(chain) == 2` and `_is_failure(recipient) == True` — i.e. every single one is the genuine self-case shape, not a side effect of anything else. This is "legitimate self-failure recovery" exactly as the brief anticipated, not noise.

Grand totals: `old_pairs=1017`, `naive_pairs=995` (1017 − 22), `new_pairs=1073` (1017 − 0 + 56).

### Gate outcome

All three conditions the brief required before proceeding were met: all 22 previously-disappearing (under the naive fix) candidates come back with valid confidence, 0 unexpected losses, and the 56 newly-introduced candidates are all verified genuine self-failure recovery. Proceeded to golden snapshot regeneration.

## Golden snapshot

`research/week5/capture_snapshot.py --check` reported `DIFFER` before regenerating (expected — the fix changes D2's raw output). After regeneration, `--check` reports `MATCH`.

Diff verification (comparing old vs regenerated snapshot's `corruption_candidates` per trace, by full chain identity, plus `loop_findings`):

- **`loop_findings`: 0 traces differ**, across all 14 — confirms D1 (`LoopDetector`) and `path_confidence` are provably untouched by this fix (D1's raw output is bit-for-bit identical).
- **`corruption_candidates`: 47 chains added, 16 chains removed, 37 chains with the same identity but changed content** (confidence/narrative/evidence), spread across 10 traces. These numbers are larger than, and not directly comparable to, the raw 22/0/56 pair-level figures above because the snapshot passes D2's raw hypotheses through `merge_hypotheses`'s Jaccard-similarity grouping (`perpetrator/src/perpetrator/detectors/merge.py`) before serialization: a merged group's final `chain` is the *union* of its members' chains, and its `confidence` is the *max* over the group. Since `merge_hypotheses` and everything upstream of D2 (extraction, `build_graph`, D1) are unmodified and deterministic, and the raw D2-level change set is fully characterized above (0 raw pairs removed, 22 raw pairs with a route/confidence change, 56 raw pairs newly added), every snapshot-level change is a mechanical, deterministic consequence of exactly those 78 raw changes propagating through the (pre-existing, untouched) Jaccard grouping — there is no other possible source of change in the pipeline. No changes were found outside `corruption_candidates`.

## Addressed-injection substrate confirmation (read-only, offline)

Reproduced the graph-construction steps of `research/week5/probe_judge_live_chain_inject.py` (parse trace, `chain_inject_outcome_policy`, `langgraph_transfer_policy`, `build_graph`, `extract_handoffs(..., text_similarity_threshold=0.15)`) against `research/week5/langgraph_chain_inject_live_trace.json`, then called `ContextCorruptionDetector().detect(graph)` directly. No network call, no judge, no API key — `judge_candidates`/`NvidiaJudgeClient` were never imported or invoked.

- **Before the fix** (frozen pre-fix `_find_downstream_failure`, same graph): **0** hypotheses.
- **After the fix**: **1** hypothesis — `chain[0]=eqJFQeSBVN0=` (agent `researcher`) -> `chain[1]=A7q1eZKnnSo=` (agent `checker`), `confidence=0.8232`, `chain_len=2` (self-case: the checker is the recipient and the failure, zero hops).

This confirms the fix resolves the exact bug that motivated it: D2 now produces the genuine `researcher->checker` corruption candidate on the addressed-injection substrate.

## Files changed

- `perpetrator/src/perpetrator/detectors/context_corruption.py` — both parts of the fix.
- `perpetrator/tests/detectors/test_context_corruption.py` — 3 new tests.
- `research/week5/golden/detector_snapshot.json` — regenerated, `--check` reports `MATCH`.
- `research/week5/downstream-failure-self-case-fix.md` — this document.

`perpetrator/src/perpetrator/graph/builder.py` (`path_confidence`) was not modified.
