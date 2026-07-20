# Redaction layer (spec §5.1) — acceptance gate

**Question:** does the redaction layer catch a real-shaped secret at the output boundary while leaving real technical content — the facts a report exists to convey — untouched, in the actual fields Reporter will serialize?

**Answer: yes on both counts.** A synthetic secret shaped exactly like the real Week 3 crewai leak is fully redacted. The real killer-demo (chain_inject) pipeline's genuine output — narrative, evidence quotes, judge reasoning — survives byte-identical, including the facts "beryllium" and "Elena Voss".

## Scenario 1: synthetic crewai-leak-shaped secret

**Why synthetic, not the real historical blob.** The original crewai leak (`research/week3/findings.md`) was `git reset` + `gc --prune`'d off the object store — confirmed unreachable via `git cat-file -e`. The trace file currently on disk (`research/week3/canary/foreign_trace.json`) is the recaptured, gate-verified-clean version and contains no secret to test against. Recovering the purged blob to use as a test fixture would undo that Week 3 cleanup. This scenario instead reproduces the leak's *shape* — an `str(obj.__dict__)`-style attribute dump with an `api_key` field — using a synthetic, clearly-marked-fake key value, as if a D2 candidate's lost content happened to include a serialized LLM object.

Verbatim (`research/week6/redaction-gate-output.txt`):

```
BEFORE narrative: Lost content: {'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', 'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz', 'base_url': 'https://integrate.api.nvidia.com/v1'}
BEFORE quote:     {'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', 'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz', 'base_url': 'https://integrate.api.nvidia.com/v1'}
AFTER  narrative: Lost content: {'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', 'api_key': '[REDACTED:nvidia_key]', 'base_url': 'https://integrate.api.nvidia.com/v1'}
AFTER  quote:     {'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', 'api_key': '[REDACTED:nvidia_key]', 'base_url': 'https://integrate.api.nvidia.com/v1'}
```

The key is gone from both fields; everything else (`model`, `base_url`) survives untouched, showing the replacement is targeted, not a blanket wipe.

## Scenario 2: real killer-demo (chain_inject) content, in the real output fields

Ran the actual production pipeline (`parse_trace_file` → `chain_inject_outcome_policy`/`langgraph_transfer_policy` → `extract_handoffs` → `build_graph` → `LoopDetector`+`ContextCorruptionDetector` → `merge_hypotheses`) against the committed trace, then the real judge (`judge_candidates`, replaying the committed live verdict fixture) — the same pipeline `perpetrator/tests/deep/test_chain_inject_verdict.py` already exercises. D2 found its one known candidate.

Verbatim:

```
BEFORE narrative: Handoff eqJFQeSBVN0= -> A7q1eZKnnSo= transferred only 95% of the source event's content; a downstream failure (event A7q1eZKnnSo=, outcome-signaled) was reached from this handoff via the causal graph.
AFTER  narrative: Handoff eqJFQeSBVN0= -> A7q1eZKnnSo= transferred only 95% of the source event's content; a downstream failure (event A7q1eZKnnSo=, outcome-signaled) was reached from this handoff via the causal graph.
BEFORE quote [outputs]: - The Kestrel Mk-IV  rangefinder weighs 3 .2 kilograms.
- The  Kestrel Mk-IV has a  maximum range of 47  miles.
- The Kestrel  Mk-IV was designed  by Elena Voss in 198 7.
- The Kestrel Mk- .
- The Kestrel Mk-I V is certified under  safety standard DN- 4412.
- The Kestrel  Mk-IV's housing is m achine
AFTER  quote [outputs]: - The Kestrel Mk-IV  rangefinder weighs 3 .2 kilograms.
- The  Kestrel Mk-IV has a  maximum range of 47  miles.
- The Kestrel  Mk-IV was designed  by Elena Voss in 198 7.
- The Kestrel Mk- .
- The Kestrel Mk-I V is certified under  safety standard DN- 4412.
- The Kestrel  Mk-IV's housing is m achine
BEFORE quote [outcome]: status=ok outcome=failure
AFTER  quote [outcome]: status=ok outcome=failure
BEFORE quote [lost_content]: IV's optical path uses a beryllium prism
AFTER  quote [lost_content]: IV's optical path uses a beryllium prism
BEFORE reasoning: The lost content explicitly states the material composition (beryllium) of a prism in the optical path, directly addressing the missing information that caused the completeness failure.
AFTER  reasoning: The lost content explicitly states the material composition (beryllium) of a prism in the optical path, directly addressing the missing information that caused the completeness failure.
```

**Which facts actually landed where, confirmed by dry run before writing assertions (not assumed):**
- `narrative` carries no fact content at all — only event IDs and a transfer percentage. No fact assertion is made against it; only byte-identity is checked, and it holds.
- `evidence[field="lost_content"].quote` carries "beryllium" — the fact the whole gate is anchored on. Byte-identical after redaction.
- `evidence[field="outputs"].quote` carries "Elena Voss" as well (and a whitespace-fractured "DN- 4412", not asserted on due to the odd formatting — not worth a brittle match when "Voss" and "beryllium" already give two clean, independently-verified facts). Byte-identical after redaction.
- Judge `reasoning` repeats "beryllium" causally. Byte-identical after redaction.

No PII/secret pattern fired on any of this text — correctly, since none of it is a secret or PII shape.

## PII precision summary (Task 2, full detail in `pii-pattern-corpus-scan-output.txt`)

Two real false-positive classes found on Corpus v1 (14 traces) and narrowed in response to the actual data, not guessed ahead of it:
- `email` matched `n@app.post`-shaped Python decorators — root cause: `Payload.flat_text()` carries still-JSON-escaped source code, so an escaped `\n\n` before a decorator leaves a literal backslash-n character sequence, and the bare `n` right before `@` read as a local part. Fixed with a `(?<!\\)` lookbehind.
- `ipv4` matched `0.0.0.0` (bind-all boilerplate) and `192.0.2.1` (RFC 5737 TEST-NET-1, reserved for documentation, never a real host). Fixed with a negative lookahead excluding both.

After narrowing: 0 matches, 0 false positives across all 14 Corpus v1 traces and the killer-demo trace. This is an honest null result, not tuning noise — Corpus v1 is synthetic AI-generated dev-tool traces (bookmark manager, todo list, etc.) with no real PII to begin with, so recall isn't demonstrated here; the absence of false positives on real code content is.

## Scope (as decided)

Secrets are the hard blocker — nvapi-/sk-/AKIA/generic api_key/Bearer, plus a generic high-entropy fallback for unrecognized shapes, verified not to trip on git SHAs or this project's own short `candidate_id` format. PII is regex, high-confidence only: email, IPv4, phone — no name detection (would strip legitimate facts like "Elena Voss", which this gate specifically confirms survives). Internal URLs, paths, and project names are explicitly out of scope — unbounded surface, not required by spec §5.1.

## Enforcement

This gate document is the human-readable record. The permanent, always-run enforcement is four pytest files, part of the normal suite (`cd perpetrator && .venv/Scripts/python.exe -m pytest -q`):
- `perpetrator/tests/redact/test_patterns.py` — pattern-level unit tests, including the narrowing regressions above.
- `perpetrator/tests/redact/test_engine.py` — composed `redact_text()` behavior.
- `perpetrator/tests/redact/test_boundary.py` — output-boundary walker unit tests.
- `perpetrator/tests/redact/test_acceptance_secret_leak.py` + `test_acceptance_no_false_positives.py` — this gate's own two scenarios, re-run on every test invocation.

Detectors (D1/D2) are untouched by this work — redaction is applied only at the two output model types (`RootCauseHypothesis`, `JudgeVerdict`), never upstream. The golden snapshot (`research/week5/capture_snapshot.py --check`) remains `MATCH`.
