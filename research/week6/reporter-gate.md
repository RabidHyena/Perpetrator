# Reporter (spec §4.7) — acceptance gates

**Question 1 (Gate 1 — readability):** on real killer-demo (chain_inject) data, does a report reader who knows nothing about the engine's internals understand "here's the culprit (loop, certain)" vs "here's a suspicion and why (corruption, judged)" — with and without `--deep`?

**Question 2 (Gate 2 — redaction):** does redaction survive intact through both renderers, or can Reporter bypass it?

**Answer: yes on both.** Verbatim below.

## Gate 1: killer-demo, both `--deep` modes, verbatim

Full output: `research/week6/reporter-killer-demo-output.txt`, produced by `research/week6/reporter_killer_demo_gate.py` against the real pipeline (`parse_trace_file` → `chain_inject_outcome_policy`/`langgraph_transfer_policy` → `extract_handoffs` → `build_graph` → `LoopDetector`+`ContextCorruptionDetector` → `merge_hypotheses`) on the committed trace, with the recorded live judge verdict fixture. This trace has no loop findings — `loop_findings` is empty on this substrate (checker receives corrupted context and fails directly, no repeated call signature) — so only the D2 section renders; that is itself expected, not a gap.

### Without `--deep`

```
Corruption candidates (unranked set)
┌───────────────────────────────── [CANDIDATE] context_corruption ─────────────────────────────────┐
│ handoff: eqJFQeSBVN0= -> A7q1eZKnnSo=                                                            │
│ lost content: IV's optical path uses a beryllium prism                                           │
│ confidence: 0.82                                                                                 │
│ ⚠ --deep not run. Run --deep for causal analysis.                                                │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

A reader with zero context sees: something specific was lost (beryllium prism), on a specific handoff, tagged `CANDIDATE` (not a bare fact), and an explicit instruction for how to get more. No causal claim is made — the report does not say *why* this caused anything, only what's suspicious.

### With `--deep`

```
Corruption candidates (unranked set)
Judge verdict for this run: decisive
┌───────────────────────────────── [CANDIDATE] context_corruption ─────────────────────────────────┐
│ handoff: eqJFQeSBVN0= -> A7q1eZKnnSo=                                                            │
│ lost content: IV's optical path uses a beryllium prism                                           │
│ confidence: 0.82                                                                                 │
│ judge rank 1, relevance 1.00:                                                                    │
│ The lost content explicitly states the material composition (beryllium) of a prism in the        │
│ optical path, directly addressing the missing information that caused the completeness failure.  │
│ ⚠ Semantic judgment by the LLM judge, not a deterministic fact.                                  │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

Same candidate, now with the judge's causal explanation attached — and immediately followed by the caveat that this is a semantic LLM judgment, not a deterministic fact. A reader sees the answer to "why" *and* the honest epistemic status of that answer in the same breath, not in a footnote elsewhere.

### `--json`, with `--deep`

```json
{
  "schema_version": 1,
  "loop_findings": [],
  "corruption_candidates": [
    {
      "candidate": { "chain": ["eqJFQeSBVN0=", "A7q1eZKnnSo="], "failure_type": "context_corruption", "confidence": 0.823, "...": "..." },
      "judged": { "candidate_id": "eqJFQeSBVN0=->A7q1eZKnnSo=", "rank": 1, "semantic_relevance": 1.0, "reasoning": "..." }
    }
  ],
  "judge_ran": true,
  "judge_decisive": true,
  "judge_abstention_reason": null,
  "judge_model": "nvidia/llama-3.3-nemotron-super-49b-v1.5",
  "engine_version": null,
  "config": null
}
```

`loop_findings` and `corruption_candidates` are separate top-level fields — a programmatic consumer gets the same D1/D2 split the terminal render shows visually, without having to parse tags out of prose. `judge_ran: true` is explicit, not inferred from `judge_decisive` being non-null. Full output (with all evidence fields) in `reporter-killer-demo-output.txt`.

## Gate 2: redaction survives both renderers

`perpetrator/tests/report/test_acceptance_redaction.py` — reuses the exact synthetic leak-shaped fixture from the redaction plan's own acceptance test (`nvapi-FAKEkeyForTestingOnly1234567890ABCxyz`, never a real value). Both assertions pass:
- `render_terminal(...)`: fake key absent, `[REDACTED:nvidia_key]` present.
- `render_json(...).model_dump_json()`: fake key absent, `[REDACTED:nvidia_key]` present.

Both renderers call `redact_hypotheses`/`redact_verdict` at the top of their function bodies, before any text or JSON structure is built — Reporter cannot bypass redaction because there is no code path in either renderer that reads `.narrative`/`.evidence[].quote`/`.reasoning`/`.abstention_reason` before that call.

## A note on getting Gate 1 to run at all: a Windows console-encoding bug, not a logic bug

The first run of `render_terminal` crashed with `UnicodeEncodeError` inside `rich`'s own Windows legacy-console renderer — `Console(record=True)` still writes through the *real* stdout/console by default even though `record=True` is set, and the caveat's `⚠` (U+26A0) glyph can't be encoded on this environment's active codepage (cp1251). Fixed by giving the internal `Console` an `io.StringIO()` file target (`terminal.py`), so `render_terminal` truly never touches a live console, matching the plan's own stated design ("no printing to a live console"). A second, separate instance of the same class of issue then hit the gate *script's own* `print()` to a redirected stdout — fixed with `sys.stdout.reconfigure(encoding="utf-8")` at the top of `reporter_killer_demo_gate.py`. Neither fix touched rendering logic or test assertions; both are output-encoding-boundary fixes.

## Golden snapshot and full suite

```
210 passed, 1 skipped
```
(193 from the Week 6 redaction baseline + 17 new report tests.)

```
capture_snapshot.py --check -> MATCH
```

Reporter never touches detectors, Extraction, Ingest, or the graph builder — it only reads an already-computed `MergeResult`/`JudgeVerdict`.

## Addendum: terminal UI strings translated to English (post-README-planning)

`_JUDGE_CAVEAT`, `_NO_DEEP_HINT`, `_UNRANKED_HINT`, and the empty-result message were originally hardcoded Russian (this session's own working language) — a real product gap, not a README wording issue: an English-speaking user running the actual `perp` CLI would hit this text live, not just in documentation. Fixed at the root (`terminal.py`'s four string constants translated, meaning preserved exactly), not glossed over in a doc. `capture_snapshot.py --check` stayed `MATCH` throughout, confirmed rather than assumed — the golden snapshot captures raw detector `RootCauseHypothesis` output directly from `merge_hypotheses()` and never touches `render_terminal`, so a Reporter-layer string change cannot affect it. Full suite re-ran green (223 passed/1 skipped, current baseline including CLI). This file's quoted blocks above and `reporter-killer-demo-output.txt` were both regenerated to match.

## Scope note (repeated from the plan, for anyone reading this gate doc standalone)

Cost hotspots, parsing statistics, and `engine_version`/`config` population (spec §4.7/§5.2's full MVP list) are deliberately left to the future CLI plan — none of them are reachable from a `MergeResult`-only interface (cost hotspots need raw `Event.cost_usd`, empty on all of Corpus v1 per the D3 gate; parsing stats live on `ParseResult`, a different Ingest-stage object; engine version/config are process-level metadata Reporter has no access to). `render_json` accepts `engine_version`/`config` as optional parameters so the schema has the right shape today without inventing data to fill it.
