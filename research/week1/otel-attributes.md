# OTel attribute observations — Task 3 smoke test

Recorded 2026-07-12. Source: one real `ainvoke` call via `scripts/smoke_trace.py`
(Project NoOB, branch `week1-otel-instrumentation`), captured by the local OTel Collector
to `output/traces/noob-traces.json`. Instrumentation library:
`opentelemetry-instrumentation-langchain==0.62.1` (openllmetry/Traceloop).

All data below is copied verbatim from the captured trace file / `trace_utils.py` output,
not paraphrased.

## Parser / instrumentation-library version matrix

Tracks which content-attribute schema each observed `opentelemetry-instrumentation-langchain`
version emits, since this directly determines how `trace_utils.py`/`compare_handoff.py` must
extract prompt/completion text. Add a row whenever a different pinned version is observed.

| Library version | Schema | Prompt-side attribute(s) | Completion-side attribute(s) | Notes |
|---|---|---|---|---|
| `0.62.1` | Consolidated JSON (`gen_ai.*` stable semconv) | `gen_ai.system_instructions` (system msg only), `gen_ai.input.messages` (JSON array, all other input turns) | `gen_ai.output.messages` (JSON array) | No indexed `gen_ai.prompt.N.*`/`gen_ai.completion.N.*` keys exist. `compare_handoff.py` (Task 5) must JSON-parse these and extract decoded message text — see below; raw-string substring/diff matching on the JSON envelope is invalid due to JSON escaping. |

## Span names produced

- `smoke_test` — depth 0 (root, from `root_span("smoke_test")`), 0 attributes (the smoke
  script does not pass any `**attrs` to `root_span`, unlike production's
  `root_span("noob_run", session_id=session_id)` in `cli.py:75`).
- `smoke_node` — depth 1 (from `traced_node("smoke_node", _smoke)`), 1 attribute:
  `agent = "smoke"`.
- `RetryingChatOpenAI.chat` — depth 2, 22 attributes. **This is the exact, real span name
  `opentelemetry-instrumentation-langchain` produced** — it is derived from the LangChain
  class name (`RetryingChatOpenAI`, project-NoOB's retry subclass of `ChatOpenAI`), not a
  fixed/generic name. It will differ if a different LLM wrapper class is used elsewhere in
  the pipeline.

All three spans share one `traceId`: `e9b6a215729cdde2e25c25e4fb272e37`. Parent chain
(via `parentSpanId`): `smoke_test (f99b051658936037)` ← `smoke_node (8dbe3c823ac7924a)` ←
`RetryingChatOpenAI.chat (c4fa5379c21b1eab)`.

## SURPRISE: content schema is NOT the indexed `gen_ai.prompt.N.content` format the brief assumed

The brief's Step 5/6 assumed the older openllmetry convention: indexed attributes
`gen_ai.prompt.{N}.content`, `gen_ai.prompt.{N}.role`, `gen_ai.completion.{N}.content`, etc.
**Version 0.62.1 of `opentelemetry-instrumentation-langchain` does not emit these at all.**
Instead it emits three consolidated, JSON-encoded string attributes per LLM span, following
the newer stable `gen_ai.*` semantic conventions:

- `gen_ai.system_instructions` — JSON array holding the system message only.
- `gen_ai.input.messages` — JSON array holding all non-system input messages (both human
  and prior assistant turns), in order.
- `gen_ai.output.messages` — JSON array holding the model's response message(s).

There are no `.N.` indexed attribute keys anywhere on the LLM span. This means
`check_attribute_limits.py`'s gap-detection regex (`\.(\d+)\.`) finds zero indices on this
span and its GAP check is a structural no-op here — it neither fails nor meaningfully
verifies per-message capture for this instrumentation version. Completeness had to be
verified by JSON-parsing the consolidated attributes instead (done below). **Task 5's
`compare_handoff.py`, which the brief says depends on a real substring distinguishing
"prompt" vs "completion" attributes, must key off `gen_ai.input.messages` (prompt side) vs
`gen_ai.output.messages` (completion side) — not `gen_ai.prompt.N` / `gen_ai.completion.N`,
which do not exist in this version.** `content_attrs()` in `trace_utils.py` still finds both
correctly because it substring-matches on `"prompt"`... actually note: neither
`gen_ai.input.messages` nor `gen_ai.output.messages` contains the substring `"prompt"` —
`content_attrs()`'s `CONTENT_KEY_HINTS = ("prompt", "completion", "content", "message")`
still matches them via the `"message"` hint, so the helper works, but anyone filtering
specifically on `"prompt"`/`"completion"` substrings (as the brief's Step 6 instructed us to
document) would find nothing. The real distinguishing substring is `"input"` vs `"output"`.

**IMPORTANT: `content_attrs()` silently excludes `gen_ai.system_instructions`.** The attribute key
`"gen_ai.system_instructions"` does not contain any of the four hint substrings
(`"prompt"`, `"completion"`, `"content"`, `"message"`), so `content_attrs()` filters it out.
This means any code importing `content_attrs()` from `trace_utils.py` (including Task 4's
`check_attribute_limits.py` and Task 5's `inspect_trace.py` and `compare_handoff.py`) will NOT
see the system prompt content—only input/output messages will be included in the helper's output.
Plan accordingly if Task 5 needs the system message for comparison or analysis.

## Exact captured content, verbatim from the trace file

`gen_ai.system_instructions` (len 59, raw string value):
```
[{"type": "text", "content": "You are a terse assistant."}]
```

`gen_ai.input.messages` (len 613, raw string value — full, untruncated):
```
[{"role": "user", "parts": [{"type": "text", "content": "Say hello in exactly 3 words."}]}, {"role": "assistant", "parts": [{"type": "text", "content": "Hello there friend"}]}, {"role": "user", "parts": [{"type": "text", "content": "Now say goodbye in exactly 3 words."}]}, {"role": "assistant", "parts": [{"type": "text", "content": "Goodbye for now"}]}, {"role": "user", "parts": [{"type": "text", "content": "Now count to 3."}]}, {"role": "assistant", "parts": [{"type": "text", "content": "One two three"}]}, {"role": "user", "parts": [{"type": "text", "content": "Now say hello again in exactly 3 words."}]}]
```
Parses to exactly 7 JSON entries, matching the 7 non-system messages of `_HISTORY`
(4 user + 3 assistant), in original order, content byte-identical to the source constants.
Combined with `gen_ai.system_instructions` (1 entry), all 8 messages of `_HISTORY` are
accounted for with zero drops.

`gen_ai.output.messages` (len 109, raw string value — full, untruncated):
```
[{"role": "assistant", "parts": [{"type": "text", "content": "Hello there again"}], "finish_reason": "stop"}]
```
The embedded completion text `"Hello there again"` is exactly 17 characters — identical,
character-for-character, to the smoke script's own stdout: `LLM responded: Hello there again`
/ `response length (chars): 17`. No ellipsis, no `[truncated]` marker, no mismatch. (Note:
the *raw attribute's* total length, 109 chars, is larger than 17 because the attribute is a
JSON envelope around the completion text, not the bare completion string — the brief's
Step 5 assumed a bare-string completion attribute. The envelope adds no data loss; it's
additional structure, not truncation.)

A full-file scan of `noob-traces.json` (3878 bytes total) for `...`, `[truncated`,
`TRUNCAT`, and `…` found zero matches anywhere in the file.

## Other observed attributes on the LLM span (full list, 22 total — well under the old
default `OTEL_ATTRIBUTE_COUNT_LIMIT` of 128 and the configured override of 1024)

```
traceloop.workflow.name
traceloop.entity.path
traceloop.association.properties.ls_provider   = "openai"
traceloop.association.properties.ls_model_name = "x-ai/grok-4.3"   (see note below)
traceloop.association.properties.ls_model_type = "chat"
traceloop.association.properties.ls_temperature = 0.2
traceloop.association.properties.ls_max_tokens = 16384
gen_ai.provider.name       = "openai"
gen_ai.operation.name      = "chat"
gen_ai.request.model       = "x-ai/grok-4.3"
gen_ai.request.max_tokens  = 16384
gen_ai.request.temperature = 0.2
gen_ai.system_instructions (see above)
gen_ai.input.messages (see above)
gen_ai.response.model      = "x-ai/grok-4.3-20260430"
gen_ai.response.id         = "gen-1783852750-iiyFePJd2zD7HSyDyAHS"
gen_ai.usage.input_tokens  = 266
gen_ai.usage.output_tokens = 481
gen_ai.usage.total_tokens  = 747
gen_ai.usage.cache_read.input_tokens = 192
gen_ai.output.messages (see above)
gen_ai.response.finish_reasons = ["stop"]
```

Note on the model name appearing above: `config.yaml`'s configured model
(`x-ai/grok-4.1-fast`) is deprecated by the provider (OpenRouter/xAI) as of this run and
returns HTTP 404. This smoke run used a temporary, fully-reverted local substitution
(`x-ai/grok-4.3`) purely to obtain real trace evidence for this checklist — see
`task-3-report.md` for full details. `config.yaml` itself is unchanged in the repo (verified
`git diff` clean). This is a config/provider issue unrelated to the OTel instrumentation
being validated, but the human should pick the actual model for Task 4 before it runs.

## `agent` / session attribute confirmation

- `smoke_node`'s `agent = "smoke"` attribute is present exactly as `traced_node` produces it
  (`name.removesuffix("_node")`). Confirmed working as designed.
- No `session_id` attribute appears anywhere in this trace, because `smoke_trace.py` calls
  `root_span("smoke_test")` with no extra kwargs (per the brief's exact given code). This is
  expected, not a defect — production code (`cli.py:75`) calls
  `root_span("noob_run", session_id=session_id)`, so `session_id` capture was not exercised
  by this smoke test at all and remains unverified by Task 3. It was validated by
  Task 2 review, per the task description, but this smoke run adds no new evidence for it.

## Three-level nesting

Confirmed exactly as the brief predicted: `smoke_test` (depth 0) → `smoke_node` (depth 1,
`agent=smoke`) → `RetryingChatOpenAI.chat` (depth 2, the LLM call). All three spans share
`traceId = e9b6a215729cdde2e25c25e4fb272e37`.

## Other surprises

- The OTel Collector, once started, holds the trace output file open by file descriptor.
  Deleting the file from the host (`rm -f output/traces/noob-traces.json`) while the
  collector container is already running does **not** cause a fresh file to reappear on
  next write — the container keeps writing to the now-unlinked inode, invisible to the host
  filesystem. A `docker compose restart otel-collector` after clearing the trace file is
  required if the collector was already running from a previous session. This is a Windows/
  Docker-volume operational detail, not a defect in Task 1/2's collector config — but it
  means the brief's Step 4 command sequence (`up -d` then `rm -f`) only reliably produces a
  fresh file if the collector container was not already running, or is restarted after the
  `rm -f`.
- Attribute count (22) stayed low regardless of the 8-message multi-turn history because
  the consolidated-JSON schema doesn't grow the attribute *count* with message count the way
  the old indexed-attribute schema would have — it grows individual attribute *value length*
  instead. This means the "near old default cap of 128" check in
  `check_attribute_limits.py` is unlikely to ever fire for LLM-call spans under this
  instrumentation version, regardless of how long the conversation history gets. The
  meaningful limit to watch for long real pipeline content is
  `OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT`, not `OTEL_ATTRIBUTE_COUNT_LIMIT` — and this smoke
  test's messages were all short (longest single value 613 chars), so it does not by itself
  prove the 131072-char value-length override prevents truncation on long content (e.g. a
  full generated source file in a real pipeline run). That remains to be seen in Task 4.

## Provider migration re-verification: NVIDIA NIM (`meta/llama-3.3-70b-instruct`)

Re-ran the full a–d checklist after migrating the LLM provider from OpenRouter/xAI to NVIDIA
NIM (`https://integrate.api.nvidia.com/v1`, `LLM_BASE_URL`/`LLM_MODEL`/`NVIDIA_API_KEY` env-var
override, commit `803b53d`). Two runs, same OTel Collector, restarted first to avoid the
stale-file-handle issue noted above.

**(a) LLM-call span exists, `gen_ai.*` attributes present:** confirmed on both runs — same 22
attribute keys as the OpenRouter run (span name still `RetryingChatOpenAI.chat`, schema
unchanged: `0.62.1`'s consolidated JSON, per the version matrix above). `traceloop.association.
properties.ls_model_name` / `gen_ai.request.model` = `"meta/llama-3.3-70b-instruct"`,
`gen_ai.provider.name` = `"openai"` (NVIDIA NIM is OpenAI-API-compatible, so the instrumentation
reports the wire protocol, not the actual backend).

**(b) Prompt/completion captured in full, no truncation:** confirmed on both runs. Standard
smoke run (short history): `gen_ai.input.messages` real length 632 chars (via
`content_attrs()`), `gen_ai.output.messages` real length 124 chars, embedded completion text
matched the script's own printed output exactly.

**Long-content stress run (new, not part of Task 3 — requested to properly exercise
`OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT=131072`):** a synthetic history with one human message
padded to 36,060 chars (previous smoke test's longest captured value was only 613 chars, far
short of the 131072 limit). Result: `gen_ai.input.messages` captured at **36,308 chars**
(verified via `content_attrs()` — the real extracted string length, not the raw OTLP JSON
attribute-value wrapper), JSON-parses to exactly 3 messages, and the padded message's content
is **byte-identical, in full**, to the source text (`"The quick brown fox jumps over the lazy
dog. " * 800`, verified via direct substring containment check). Zero truncation markers. This
is the first evidence in this project that content meaningfully larger than the old default
value-length limit survives uncut — the override is doing real work, not just sitting unused.

**(c) Parentage root → agent → llm, shared `trace_id`:** confirmed on both runs — three
distinct depths (0/1/2) each, one shared `traceId` per run (`c24ecafb...` for the short run,
`2a74611c...` for the long run).

**(d) Attribute-limit env vars hold:** confirmed — 22 attributes per LLM span on both runs
(same structural ceiling as the OpenRouter run, independent of message length, per the
"Other surprises" note above: this schema grows attribute *value length*, not attribute
*count*, with conversation length). `check_attribute_limits.py` printed `OK` on both.

**Checklist a–d: PASS on the NVIDIA endpoint**, including the long-content case Task 3 could
not exercise. No provider-specific content-capture regression observed.

## Reasoning-model content: `reasoning_content` is NOT captured (model: `nvidia/llama-3.3-nemotron-super-49b-v1.5`)

This model returns a separate `reasoning_content` field in its raw chat-completion response
(confirmed directly via the OpenRouter-compatible API — verified in a raw, non-instrumented API
call outside the trace pipeline) distinct from the final `content` field, and this reasoning
can be substantial (450+ tokens of chain-of-thought observed for a two-word final answer in
isolated testing). **`opentelemetry-instrumentation-langchain==0.62.1` does not capture this
field anywhere in the trace.** Checked exhaustively across all 12 LLM-call spans in
`traces/run-1-todo.json`: the full attribute-key set has no `reasoning`/`reasoning_content` key
(only `gen_ai.response.finish_reasons`, an unrelated key that happens to substring-match
"reason"), and `gen_ai.output.messages` itself contains only the final `content` field per
message — no reasoning field embedded inside its JSON either. The model's internal reasoning is
real (it materially inflates `gen_ai.usage.output_tokens`, see the token-count caveat in
`findings.md`/Task 4 notes) but is entirely invisible in the captured trace. If Week 2+'s Event
schema or Suppression logic ever needs reasoning-model chain-of-thought as a distinct signal,
this instrumentation version cannot supply it — only the final answer is captured.
