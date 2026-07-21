# Known limitations

Everything below is a **deliberate, verified gap** — found in a full code review of the repository, assessed, and consciously not closed. It is written down so a reviewer can tell debt that was measured apart from debt that was forgotten. Nothing here blocks the tool from doing what the README says it does.

Line references are to the commit that introduced this file; treat them as pointers, not addresses.

---

## 1. Implemented and tested, but not reachable from the CLI

These are working, covered library APIs with no `perp analyze` route to them. They are not dead code — they are capability that ships without a command attached.

**Graph serialization** — `graph/builder.py:20` (`to_json`) and `:41` (`to_graphml`). Both are exercised by `tests/graph/test_serialization.py`, but no CLI flag calls them.

> **If either is ever wired up, it must go through `redact/boundary.py` first.** They serialize whole `Event` objects — raw payload messages and `attrs` — so a naive `--dot`/`--graphml` flag would emit unredacted trace content. `redact/boundary.py` already names `--dot` among the paths it guards, and today it guards `RootCauseHypothesis`/`JudgeVerdict` only. This is the single highest-consequence item on this page.

**Judge verdict caching** — `deep/judge.py`'s `cache` parameter and `JudgeVerdict.cached`. Covered by `tests/deep/test_judge.py::test_judge_caches_verdicts_by_payload_hash_and_does_not_call_twice`. `cli.py:_run_judge` now builds one `cache` dict and shares it across every `group_by_failure` group's `judge_candidates` call, so `cached=True` is reachable in a real run whenever two groups happen to produce an identical prompt. What is still unimplemented is cross-run persistence: the cache lives only for the lifetime of one `perp analyze --deep` invocation and is discarded on exit. That needs a persistence decision (where, keyed how, invalidated when) that no measured need has forced yet.

## 2. Declared but never produced

Fields whose consumers are written and correct, but which nothing upstream ever populates. The consuming branches are therefore unreachable on any trace this pipeline can currently ingest.

**`Payload.truncated_at_capture`** (`models.py:39`) — read in three places in `extraction/`, and gates D2's exemption branch at `detectors/context_corruption.py:134`, but **no ingest schema row ever sets it**. Spec 4.2 point 4 requires capture-truncated payloads to be excluded from loss estimates; the mechanism exists end-to-end except for the producer, because no ingested trace format has yet exposed a truncation marker to read. The guard is correct and inert.

**`Event.cost_usd`** (`models.py:86`) — set to `None` by both schema rows, read by nothing.

**`LossReport.lost_sections`** (`models.py:118`) — self-documented as unimplemented in the model's own docstring; structured mode populates `lost_fields`, text mode populates `lost_spans`, nothing populates this.

**`EventKind.TOOL_CALL` / `RETRIEVAL` / `ERROR`** (`models.py:12–15`) — only `LLM_CALL` and `DECISION` are ever constructed by ingest. `TOOL_CALL`'s unused status is acknowledged in `detectors/loop.py`'s docstring; the other two are not.

**`NodeVisit.events`** (`detectors/loop.py:69`) — populated, never read; only `.representative` is used.

**`TransferMechanics.control_transfer` values `"linear"` and `"cycle_back"`** (`models.py:69`) — `adapters/langgraph.py:langgraph_transfer_policy` is the only transfer policy `cli.py` applies (`cli.py:102`), and it can only return `"dispatch"` or `None` (it returns `"dispatch"` on `__pregel_push` evidence and otherwise declines to guess between a first-ever linear call and a genuine cycle-back retry, per its own docstring). Neither string is ever produced as a `control_transfer` value anywhere in `src/perpetrator/`; both appear only in the `Literal` type declaration and in comments/allowlist code describing the distinction the adapter deliberately does not make. `LoopDetector.detect`'s positive-allowlist filter (`detectors/loop.py:181`, which excludes `"dispatch"` and `"linear"` from repeat candidacy) is therefore inert with respect to `"linear"`/`"cycle_back"` on any trace this pipeline can currently ingest — it only ever does work against `"dispatch"`, i.e. `file_generator`'s `Send()` fan-out. Measured: `control_transfer` distribution over every event in the kanban, bookmarks and jobqueue corpus traces is `{None, "dispatch"}` only.

**`_group_node_visits` folds every agent's top-level `decision` event into one merged node-visit** (`detectors/loop.py:73`) — node-visits are grouped by `parent_id`. All top-level `decision` events across every agent in a trace share one common `parent_id` (the root/session span, e.g. `a3f52a16d69f2e96` in `week2-run-7-kanban.json`), so they collapse into a single `NodeVisit` attributed to whichever agent's decision is chronologically first. This does not affect the fix-loop repetition D1 is aimed at — those visits are formed by grouping each `decision` event's own id as the `parent_id` of its `llm_call` children, a separate and correctly-functioning key — but it means the root-level `decision` markers themselves are never individually analyzable by D1. Latent grouping artifact, not a known false positive.

## 3. Unwired

**`extraction/text_fuzzy.py`** — `match_text_fuzzy` has no caller. Self-documented in the module's own docstring ("Not wired into extract_handoffs() as of Week 3 ... kept available but unwired"). Carries an optional dependency (`datasketch`) whose absence is the one skipped test in the suite.

**`suppression/frequency.py:17`** — `BackgroundIndex.is_background_block` is public and has no caller.

## 4. Test guarantees weaker than they look

**`tests/test_cli.py:285`** — `test_env_key_value_never_appears_in_output_even_on_failure` asserts on a mock, not on behaviour. It injects a fixed failure string that has no relationship to the key, so it would pass unchanged even if real client construction leaked the key into an exception message. The real key-reading path (`os.environ.get` in `openai_compat.py`/`anthropic.py`) is never exercised by it. Genuine coverage of that property today comes from `test_deep_flag_without_api_key_fails_cleanly` (key-absent branch only) — the key-present-but-request-fails branch is untested.

**Flag-shape secret guard** — `test_no_cli_option_can_ever_receive_a_raw_secret_value` scans flag literals in `cli.py`. A flag assembled at runtime from a variable would evade it. It is a strong structural guard, not a proof.

## 5. Scope boundaries, documented elsewhere

Not repeated here in full: outcome recognition covers exactly the two conventions this project has built; the judge's causal-reasoning quality is validated on nemotron only, other providers being structurally supported but unbenchmarked. See `README.md` and the acceptance tests in `perpetrator/tests/test_cli.py`.

The one-shared-failure boundary is gone: `cli.py:_run_judge` now judges each D2 failure group independently via `group_by_failure`, sharing one client and one cache dict across the per-group `judge_candidates` calls. Measured over the project's corpus: the old one-description-per-run refusal fired on 10 of 10 candidate-producing corpus traces — `--deep` was executable on exactly one synthetic demo fixture. Grouping first removes the refusal entirely instead of loosening it.

## 6. Pre-existing lint and typing debt

`ruff check src tests` reports 0 findings (`All checks passed!`). The 5 findings this section used to describe (3 `E731` lambda-assignments and 1 `F401`/1 `E402` in tests) are fixed.

`mypy src` reports 5 errors in 4 files. What changed: `types-networkx` is now a dev dependency, which cleared the 3 `networkx` missing-stub errors this section used to list, and the two genuine typing errors this section used to list are fixed (`adapters/langgraph.py` now narrows `control` to `Literal["dispatch"] | None`; `detectors/context_corruption.py:157` now resolves `path_confidence`'s `float | None` into an intermediate variable and only assigns `chain_confidence` once it is narrowed to `float`, preserving the original `continue`-on-`None` control flow exactly). What did not change: `extraction/text_fuzzy.py`'s `datasketch` missing-stub error, correctly optional-`[fuzzy]`-extra debt, left as is.

What is new, surfaced only now that mypy can actually typecheck against real `networkx` types instead of treating the import as untyped: `graph/builder.py:45` and `:63`, and `detectors/loop.py:114`, each `Need type annotation` for a local bound to a `networkx` graph constructor. These were invisible before `types-networkx` was installed — the untyped import made every value flowing from `networkx` an implicit `Any`, so mypy had nothing to complain about. They are unrelated to the two typing errors this task set out to fix and are not touched here (`graph/builder.py` and `detectors/loop.py` are outside this task's file scope).

Also new since this section's counts were last measured: `report/pairing.py:34` — `align_verdicts_with_groups` returns its `verdicts` parameter (typed `list[JudgeVerdict] | None`, narrowed to `list[JudgeVerdict]` on the non-`None` paths) where the signature promises `list[JudgeVerdict | None]`; `list` is invariant, so mypy flags the return as incompatible even though every element really is a `JudgeVerdict`. Introduced by the per-failure-group judging work earlier on this branch (`64e4035`/`4fcaab4`), predating this task's scope and not fixed here.

Tracked deliberately rather than silenced: `ruff` is now clean; of `mypy`'s 5, one is documented optional-dependency debt (`datasketch`), three are newly-surfaced pre-existing gaps this task did not touch (out of its listed file scope), and one is pre-existing debt from work that landed on this branch before this task started.

---

## What used to be on this list

Items found in a review and **fixed** rather than documented, listed so nobody re-files them.

From the first review: the README quickstart installing no provider SDK; a missing optional SDK producing a raw traceback; `--judge-key-env`, `--judge-base-url` and a missing `--judge-model` being silently ignored per-provider; `report/` and `cli.py` importing the opt-in `deep/` layer on the default path; and the report's `config` metadata bypassing the redaction boundary.

From the second review, each with the measurement that established it:

- **The terminal report named the wrong recipient for every corruption candidate.** `report/terminal.py` printed `chain[0] -> chain[-1]`, but D2 builds `chain = [source] + path(recipient -> failure)`, so the last element is the failure. All 23 candidates on `week2-run-10-jobqueue.json` (chains 10–15 long) were mislabelled. Now `chain[1]`, the same pair `detectors/candidates.py:candidate_id` pairs verdicts on.
- **`--deep` derived the failure event from `chain[-1]`, which `merge_hypotheses` invalidates.** Merge concatenates a group's chains, so the tail is whatever the last component contributed. On `week2-run-10-jobqueue.json`: 3 distinct failures across D2's raw candidates, all real; 10 distinct chain tails after merge, 11 of 23 not failing events at all — which made `perp analyze --deep` refuse the trace with a fabricated count. `cli.py` now reads the failure off D2's own failure `Evidence` entry, which survives merge. The one-shared-failure boundary in §5 is unchanged; it is now counted honestly (3, not 10).
- **The `--deep` judge prompt bypassed the redaction boundary.** `redact/boundary.py` guards the two report renderers, but `--deep` is the one path on which trace material actually leaves the machine. `deep/prompt.py` now redacts lost content and the failure description (never `candidate_id`, which the judge must echo back verbatim). Measured: this changes no byte of any prompt Corpus v1 produces — a guard against material this corpus does not contain, not a change to what the judge was validated on.
- **A pretty-printed trace file crashed with a raw traceback.** `ingest/dispatch.py` assumed JSONL and died on line 2 of a single multi-line JSON document. It now accepts both shapes and raises a `ValueError` that `cli.py` renders as a parameter error.
- **An absent `gen_ai.task.status` made a LangGraph node span a failure.** `schema_langgraph_task.detect` never gated on that attribute, so a span without it parsed as `status="error"` and became a downstream-failure target for D2 on no evidence. Now defaults to `"ok"`, as `schema_v1` already did. Every fixture carries the attribute, so no recorded result moved.
- **D1 clustered node-visits across `trace_id`.** `detectors/loop.py` partitioned by `(agent, kind)` only, so a multi-trace export could report a "loop" spanning two independent runs — while `extraction/pruning.py` buckets by trace. Every Corpus v1 file holds one trace, so no measured result moved.

Also from the second review, not a defect: `BackgroundIndex.strip_background` now memoizes per text. Extraction strips the same payload up to `depth_window` times per index over a per-character scan; the test suite went from 90s to ~50s and the corpus-wide report run from 53s to 12s. Byte-identical `--json` output on all 20 traces.
