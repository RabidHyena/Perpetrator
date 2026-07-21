# Known limitations

Everything below is a **deliberate, verified gap** — found in a full code review of the repository, assessed, and consciously not closed. It is written down so a reviewer can tell debt that was measured apart from debt that was forgotten. Nothing here blocks the tool from doing what the README says it does.

Line references are to the commit that introduced this file; treat them as pointers, not addresses.

---

## 1. Implemented and tested, but not reachable from the CLI

These are working, covered library APIs with no `perp analyze` route to them. They are not dead code — they are capability that ships without a command attached.

**Graph serialization** — `graph/builder.py:20` (`to_json`) and `:41` (`to_graphml`). Both are exercised by `tests/graph/test_serialization.py`, but no CLI flag calls them.

> **If either is ever wired up, it must go through `redact/boundary.py` first.** They serialize whole `Event` objects — raw payload messages and `attrs` — so a naive `--dot`/`--graphml` flag would emit unredacted trace content. `redact/boundary.py` already names `--dot` among the paths it guards, and today it guards `RootCauseHypothesis`/`JudgeVerdict` only. This is the single highest-consequence item on this page.

**Judge verdict caching** — `deep/judge.py`'s `cache` parameter and `JudgeVerdict.cached`. Covered by `tests/deep/test_judge.py::test_judge_caches_verdicts_by_payload_hash_and_does_not_call_twice`, but `cli.py` never passes a cache, so `cached=True` cannot occur in a real run. Caching across runs needs a persistence decision (where, keyed how, invalidated when) that no measured need has forced yet.

## 2. Declared but never produced

Fields whose consumers are written and correct, but which nothing upstream ever populates. The consuming branches are therefore unreachable on any trace this pipeline can currently ingest.

**`Payload.truncated_at_capture`** (`models.py:39`) — read in three places in `extraction/`, and gates D2's exemption branch at `detectors/context_corruption.py:134`, but **no ingest schema row ever sets it**. Spec 4.2 point 4 requires capture-truncated payloads to be excluded from loss estimates; the mechanism exists end-to-end except for the producer, because no ingested trace format has yet exposed a truncation marker to read. The guard is correct and inert.

**`Event.cost_usd`** (`models.py:86`) — set to `None` by both schema rows, read by nothing.

**`LossReport.lost_sections`** (`models.py:118`) — self-documented as unimplemented in the model's own docstring; structured mode populates `lost_fields`, text mode populates `lost_spans`, nothing populates this.

**`EventKind.TOOL_CALL` / `RETRIEVAL` / `ERROR`** (`models.py:12–15`) — only `LLM_CALL` and `DECISION` are ever constructed by ingest. `TOOL_CALL`'s unused status is acknowledged in `detectors/loop.py`'s docstring; the other two are not.

**`NodeVisit.events`** (`detectors/loop.py:69`) — populated, never read; only `.representative` is used.

## 3. Unwired

**`extraction/text_fuzzy.py`** — `match_text_fuzzy` has no caller. Self-documented in the module's own docstring ("Not wired into extract_handoffs() as of Week 3 ... kept available but unwired"). Carries an optional dependency (`datasketch`) whose absence is the one skipped test in the suite.

**`suppression/frequency.py:17`** — `BackgroundIndex.is_background_block` is public and has no caller.

## 4. Test guarantees weaker than they look

**`tests/test_cli.py:285`** — `test_env_key_value_never_appears_in_output_even_on_failure` asserts on a mock, not on behaviour. It injects a fixed failure string that has no relationship to the key, so it would pass unchanged even if real client construction leaked the key into an exception message. The real key-reading path (`os.environ.get` in `openai_compat.py`/`anthropic.py`) is never exercised by it. Genuine coverage of that property today comes from `test_deep_flag_without_api_key_fails_cleanly` (key-absent branch only) — the key-present-but-request-fails branch is untested.

**Flag-shape secret guard** — `test_no_cli_option_can_ever_receive_a_raw_secret_value` scans flag literals in `cli.py`. A flag assembled at runtime from a variable would evade it. It is a strong structural guard, not a proof.

## 5. Scope boundaries, documented elsewhere

Not repeated here in full: `--deep` supports one shared downstream failure per run; outcome recognition covers exactly the two conventions this project has built; the judge's causal-reasoning quality is validated on nemotron only, other providers being structurally supported but unbenchmarked. See `README.md` and the acceptance tests in `perpetrator/tests/test_cli.py`.

## 6. Pre-existing lint and typing debt

`ruff check src tests` reports 5 findings and `mypy src` reports 6. All of them predate the packaging work and none is fixed here: 3 `E731` lambda-assignments and 1 `F401`/1 `E402` in tests; 3 missing-stub errors for `networkx`, 1 for the optional `datasketch`, and 2 genuine typing errors (`adapters/langgraph.py` narrowing `str | None` to a `Literal`, `detectors/context_corruption.py` assigning `float | None` to a `float`). Tracked deliberately rather than silenced: the two typing errors are real and the stub errors are one `types-networkx` dependency away.

---

## What used to be on this list

Items found in the same review and **fixed** rather than documented, listed so nobody re-files them: the README quickstart installing no provider SDK; a missing optional SDK producing a raw traceback; `--judge-key-env`, `--judge-base-url` and a missing `--judge-model` being silently ignored per-provider; `report/` and `cli.py` importing the opt-in `deep/` layer on the default path; and the report's `config` metadata bypassing the redaction boundary.
