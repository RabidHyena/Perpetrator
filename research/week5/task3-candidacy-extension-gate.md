# Task 3.3 — D2 candidacy predicate extension: gate on `bool(lost_spans)`

**Question:** does granting D2 (`ContextCorruptionDetector`) candidacy on `bool(lost_spans)` alone — mirroring the existing `bool(lost_fields)` exemption from `loss_threshold`, text-mode's equivalent of structured mode's `lost_fields` — introduce noise on Corpus v1, or is every introduced candidate genuine lost information?

**Answer: gate CLOSED — approved with one narrow, measured exclusion.** The predicate extension is safe to build on. `bool(lost_spans)` alone introduces 212 new candidates across 10 of 14 traces; eye review found the overwhelming majority genuine. A small residual that looked boilerplate-ish in a truncated preview was investigated at full content and reduced to a single, precisely-characterized narrowing rule (`_is_pure_markup`) that excludes exactly 1 of the 212 candidates, corpus-wide, with both reference genuine candidates confirmed surviving.

## Reproduction

```bash
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check   # MATCH (post-commit)
cd perpetrator && PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe ../research/week5/measure_candidacy_extension.py | tee ../research/week5/candidacy-extension-output.txt
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```

Full per-candidate output: `research/week5/candidacy-extension-output.txt` (389 lines, all 14 traces, every introduced candidate's `lost_spans` content, run against the FINAL narrowed predicate committed in this task).

## This gate had two measurement passes — the first measured an unrelated bug, not this predicate

The first pass (407 introduced candidates) turned out to be measuring a `match_text` decode-symmetry defect (Task 3.2's extraction, comparing raw text against still-JSON-encoded text without decoding — the same defect class already fixed once in `match_structured`, commit `38d6588`). That bug was fixed and committed separately (`8dfef5b`, reviewed and approved outside this task). All numbers below are from the second pass, measured on top of that fix, which is a precondition for this predicate change, not part of it.

## Measured before/after candidate counts per trace

| Trace | baseline (pre-Task-3.3, no lost_spans clause) | `bool(lost_spans)` unconditional | final (`_is_pure_markup`-narrowed, **committed**) |
|---|---|---|---|
| week2-fix-1-bookmarks.json | 50 | 59 (+9) | 59 (+9) |
| week2-fix-2-wordcount.json | 56 | 82 (+26) | 82 (+26) |
| week2-fix-3-todo-inject.json | 0 | 0 (+0) | 0 (+0) |
| week2-fix-4-wordcount-inject.json | 98 | 115 (+17) | 115 (+17) |
| week2-run-1-todo.json | 0 | 0 (+0) | 0 (+0) |
| week2-run-10-jobqueue.json | 134 | 158 (+24) | 157 (+23) |
| week2-run-2-bookmarks.json | 63 | 81 (+18) | 81 (+18) |
| week2-run-3-wordcount.json | 79 | 105 (+26) | 105 (+26) |
| week2-run-4-tictactoe.json | 0 | 0 (+0) | 0 (+0) |
| week2-run-5-mdsite.json | 65 | 88 (+23) | 88 (+23) |
| week2-run-6-urlshort.json | 72 | 98 (+26) | 98 (+26) |
| week2-run-7-kanban.json | 93 | 115 (+22) | 115 (+22) |
| week2-run-8-expense.json | 96 | 117 (+21) | 117 (+21) |
| week2-run-9-recipe.json | 0 | 0 (+0) | 0 (+0) |
| **TOTAL** | **806** | **1018 (+212)** | **1017 (+211)** |

Only `week2-run-10-jobqueue.json` changes between the unconditional and narrowed columns (158 -> 157, +24 -> +23) — the narrowing rule removes exactly **1 of 212** candidates introduced by unconditional `bool(lost_spans)`, corpus-wide, confirmed by direct diff of the two measurement runs (not estimated).

## Every introduced candidate's disposition

The full, unedited `lost_spans` content for all 211 candidates in the committed (narrowed) predicate is in `research/week5/candidacy-extension-output.txt` — every entry there is a candidate this predicate now flags, already reviewed by eye. Categories observed, by volume:

- **Specific, substantive content (the large majority):** numbered requirements and validation rules (e.g. bookmarks "Search by Content" GET-endpoint clause), concrete NFR numbers (e.g. jobqueue's "Dashboard updates in real-time (≤5s delay)... API endpoint responds within 200ms" SLA line, urlshort's "< 500ms for 95% of requests" line), concrete schema fields (urlshort's `long_url`/`created_at`/`clicks` field list), specific error-handling/business logic (kanban's WIP-limit 400-response clause), real code logic and test assertions (expense's currency-conversion test, wordcount's `STOPWORDS` set literal). **Verdict: genuine.** These are specific facts that either transferred or didn't.
- **A small residual (~8-10 candidates out of 212) that looked boilerplate-ish in the measurement script's truncated 3-line preview:** an HTML closing-tag fragment, several CSS brace/selector-boundary fragments from the same source event, and a handful of very short (~20-char) code-fence-opener fragments. This is the category the narrowing rule addresses (below).

## The narrowing rule — how it was derived and validated

**Derivation (controller-led, from a full-content review, not the truncated preview):** the truncated 3-line script preview made roughly 8-10 candidates *look* boilerplate-ish (matching the "noise" categories flagged in this gate's Step 5 measurement report). The controller pulled the FULL, untruncated `lost_spans` for those candidates directly and found only **1 of those 8** was truly zero-content (bare HTML closing tags, `'  </script>\n</body>\n'` — 20 characters, exactly D2's internal `match_text` block size, all whitespace/tag syntax). The other 7 either carried a real (if short) identifier fragment, or had substantial content elsewhere in the same candidate's `lost_spans` list that the 3-line preview simply hadn't shown. In other words: the truncated preview *overestimated* the noise fraction by roughly 8x (8-10 estimated as noise-looking, 1 actually noise) — reading the full content, not the preview, was decisive.

**The rule** (`_is_pure_markup` in `perpetrator/src/perpetrator/detectors/context_corruption.py`): strip code-fence markers (`` ``` `` / `` ```lang ``) and HTML/XML tags (`</?tag ...>`) from a span; if fewer than 4 alphabetic characters remain, the span is pure markup and does not, on its own, grant candidacy. A `lost_spans` list must contain at least one non-pure-markup span to fire via that clause (`any(not _is_pure_markup(s) for s in lost_spans)`); `lost_fields` (structured mode) is deliberately left unconditional, since a missing JSON key name is inherently identifying — there is no "pure markup" reading of it.

**Validation against the COMPLETE set, not just the 8-candidate sample it was derived from:** re-running the full corpus-wide measurement with the rule live in `ContextCorruptionDetector.detect()` confirms it excludes exactly **1 of the 212** candidates `bool(lost_spans)` alone introduces (`week2-run-10-jobqueue.json`, pair `('debbdae7a1e599e3', 'f6a825766c62f8d7')`, `lost_spans == ['  </script>\n</body>\n']` — the same bare-HTML-tag candidate identified in the 8-sample derivation, not a different one). This was verified directly, not estimated: the pair is present in the pre-narrowing raw output and absent from the post-narrowing raw output, with every other trace's counts unchanged.

**Both reference genuine candidates confirmed surviving the narrowing:**
- jobqueue dashboard-SLA pair (`'0f86f2b2b19a6109'` and `'febca47074586eef'` sources, `lost_spans` containing `' without data loss.  \n- Dashboard updates in real-time (≤5s delay).  \n- API endpoint responds within 200ms under normal load...'`) — present in the post-narrowing output.
- bookmarks Search-by-Content pair (`'2632f763666c2b2d'` / `'bda4528c1d5cad43'` sources, `lost_spans` containing `' tags (AND logic).  \n7. **Search by Content**: GET \`/bookmarks?search=term\`...'`) — present in the post-narrowing output.

Both confirmed present by direct grep of `research/week5/candidacy-extension-output.txt` against the final committed predicate.

## Negative control

**Synthetic (unit test, `perpetrator/tests/detectors/test_context_corruption.py`):**
- `test_d2_negative_control_stays_clean_with_extended_predicate` — a fully-transferred handoff (`fraction_transferred == 1.0`, `lost_spans == []`) reaching a downstream failure must not become a candidate. Passes.
- `test_d2_candidacy_does_not_fire_when_lost_spans_are_pure_markup` — a handoff whose entire `lost_spans` list is pure markup (the same 20-char `'  </script>\n</body>\n'` block used in the corpus-derived rule) must not become a candidate even though `bool(lost_spans)` is true. Passes.
- `test_d2_candidacy_fires_via_the_real_span_in_a_mixed_lost_spans_list` — a `lost_spans` list containing one pure-markup span and one real span must still fire, via the real one. Passes.
- `test_d2_candidacy_fires_on_lost_spans_alone_even_with_high_fraction` — the original Step 8 case, confirming non-markup `lost_spans` still grants candidacy regardless of `fraction_transferred`. Passes.

**Real corpus data:** the four traces with zero candidates before AND after this task's predicate change (`week2-fix-3-todo-inject.json`, `week2-run-1-todo.json`, `week2-run-4-tictactoe.json`, `week2-run-9-recipe.json`) confirm the extended, narrowed predicate does not manufacture candidates where none existed. Additionally, direct measurement against all four traces confirms every `fraction_transferred == 1.0` handoff (81, 8, 81, and 74 handoffs respectively) has `lost_spans == []`, exactly as the LossReport/`match_text` fast-path construction guarantees — the invariant Step 6 asks to be confirmed on real data, not just assumed from the model.

## Test suite and golden snapshot

```
cd perpetrator && .venv/Scripts/python.exe -m pytest -q
```
Result: **140 passed, 1 skipped** (136 + 4 new tests, matching the stated baseline exactly).

```
cd perpetrator && .venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
```
Result after commit: **MATCH**. Diff before regeneration: `research/week5/golden/detector_snapshot.json` (1714 insertions, 142 deletions). Verified programmatically (not just read by eye): `loop_findings` (D1) is byte-identical across all 14 traces, 0 diffs — this task does not touch D1. `corruption_candidates` (D2, merged/deduped via `merge_hypotheses`, a different aggregation than the raw per-pair counts in the table above) grows from 244 to 281 entries. Spot-checked: a sampled new entry in `week2-run-6-urlshort.json` (`543d4a10462b0818 -> cd6e1bebcca53326`) traces directly back to a candidate already reviewed by eye in `candidacy-extension-output.txt` (line 288).

## Known debt for Task 3.4: fan-out duplication is not addressed by this gate

The re-quantified fan-out table (Step 5's re-measurement) shows the same causal loss appearing as a separate introduced candidate once per recipient when a source document fans out to several downstream agents (e.g. one BRD dropping the same "Search by Content" paragraph identically across 5 `file_generator` copies in `week2-fix-1-bookmarks.json`). This is a deliberate, considered non-fix, not an oversight:

- **For candidacy (this gate), it is correct as-is.** D2's job here is "is this pair suspicious," not "how many times does the same root cause appear" — each fan-out sibling genuinely, independently lost the same content, and each is a real instance of loss at that specific recipient. Suppressing duplicates at the candidacy layer would require D2 to reason about causal identity across pairs, which is out of scope for a deterministic candidate generator (spec 4.5).
- **For Task 3.4 (evidence) and the existing `merge_hypotheses` ranking, it is a known input, not yet handled.** N candidates citing byte-identical `lost_spans` content from the same source will occupy N slots in whatever ranked/deduped output downstream consumers see, potentially crowding out distinct genuine losses. This was true before this task (Task 3.1's fan-out behavior is unchanged) but is now more visible because `lost_spans` gives every one of those N candidates real, readable, distinguishing-looking content instead of an aggregate fraction.
- **Not fixed here, by design:** doing so would mean either deduplicating candidates by causal source+content in `context_corruption.py` (a candidacy-layer decision this gate's brief did not scope) or in `merge_hypotheses` (Task 4's existing, separately-specified merge/ranking logic, already documented as having its own known tie-breaker debt — `PERPETRATOR_SPEC.md`/Week 4's merge non-transitivity note). Task 3.4 and any future merge-layer work should treat "many candidates, one root cause, byte-identical `lost_spans`" as an expected shape of the input, not a bug to route around silently.

## Conclusion

**The predicate extension, with the `_is_pure_markup` narrowing, is safe to build on.** `bool(lost_spans)` alone would have introduced noise in a small, now-precisely-characterized minority (1 of 212, corpus-wide validated, not estimated) while catching two independently-reviewed reference cases of genuine loss (SLA numbers, specific numbered requirements) that `fraction_transferred`/`lost_fields` alone would miss. The narrowing lives in D2's candidacy judgment (`context_corruption.py`), not in `extraction/text.py`'s `lost_spans` computation — `lost_spans` continues to report ground truth on what didn't transfer, syntax included; D2 decides what's significant. Task 3.4 onward can depend on this predicate.
