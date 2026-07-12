# Week 1 Findings: NoOB Instrumentation & Extraction Feasibility

> **Final verdict: GO, with structured-field extraction required for fan-out handoffs.** The
> "Go/no-go" section below shows a draft NO-GO from a character-diff metric alone — it was
> superseded after verification (source-code reading + field-level check) found the metric was
> measuring the wrong thing for fan-out pairs. See **Verification** for the full reasoning; skip
> straight there if short on time.

## Instrumentation

- **Span names / content-bearing attributes actually emitted** (from `otel-attributes.md`):
  `opentelemetry-instrumentation-langchain==0.62.1` does **not** use the indexed
  `gen_ai.prompt.N.*`/`gen_ai.completion.N.*` convention the original plan assumed. It emits
  three consolidated JSON-array attributes per LLM-call span: `gen_ai.system_instructions`
  (system message only), `gen_ai.input.messages` (all other input turns), `gen_ai.output.messages`
  (the response). `content_attrs()` in `trace_utils.py` finds the latter two via its `"message"`
  hint but **silently excludes `gen_ai.system_instructions`** (no matching hint substring) —
  documented and disclosed in `otel-attributes.md`, relevant to any Week 2 code that reuses this
  helper.

- **Did `agent` attribution work correctly for all 10 node types?** **9 of 10, verified; the
  10th (`code_fixer_node`) was never exercised.** All three captured runs avoided the QA-fail →
  fix loop entirely (see Handoff table below) — two timed out before QA even ran, and the one
  that reached QA passed on the first attempt (static-site auto-pass in run-1). `code_fixer_node`
  attribution is untested by this corpus; a run that actually enters the loop (originally
  planned as "run 4") would be needed to verify it, and is deliberately deferred (see Go/no-go).
  Parallel `file_generator_node` fan-out attribution **is** confirmed working — every fan-out
  call correctly carries `agent="file_generator"` and is individually addressable by span id.

- **Did the span-limit overrides hold across all captured traces?** Yes — `check_attribute_limits.py`
  printed `OK` on all three real traces (`run-1-todo.json`, `run-2-bookmarks.json`,
  `run-3-wordcount.json`) and on both NVIDIA-endpoint smoke traces. The value-length override
  (`OTEL_ATTRIBUTE_VALUE_LENGTH_LIMIT=131072`) was concretely proven to matter, not just be set,
  by the dedicated long-content stress test in `otel-attributes.md` (36,308-char attribute
  captured intact). The count-limit override is structurally never exercised by this schema
  (attribute *count* stays ~21-22 per LLM span regardless of conversation length; the schema
  grows attribute *value length* instead — see `otel-attributes.md`'s "Other surprises").

- **Gap between what spec §3.1's `Event` schema expects and what NoOB's traces actually
  provide:**
  1. **Span nesting is not the 3-level `root → agent → llm` model the smoke test (Task 3)
     established.** In the real compiled LangGraph pipeline, `opentelemetry-instrumentation-langchain`'s
     own LangGraph auto-instrumentation inserts an additional `execute_task <node>` span
     *between* the root and both our `traced_node` span and the LLM-call span — and critically,
     our own `<agent>_node` span and the LLM-call span end up as **siblings** under
     `execute_task <node>`, not parent/child. A naive "walk up to the nearest ancestor with an
     `agent` attribute" approach to derive `Event.agent` for an LLM span will fail in production;
     the correct approach (used throughout this week's analysis scripts) is to look at the LLM
     span's *parent's other children* for the agent-bearing span, or simply derive the agent from
     the `execute_task <name>_node` span's own name. This is a real, load-bearing finding for
     Week 2's Event-schema parser, not a documentation nit.
  2. **`reasoning_content` is not captured at all** for reasoning models (verified exhaustively
     across all 25 LLM-call spans in the real corpus for `nvidia/llama-3.3-nemotron-super-49b-v1.5`
     — no attribute key contains it, and it is not embedded inside `gen_ai.output.messages`'s
     JSON either). If Week 2+ ever wants chain-of-thought as a distinct signal, this
     instrumentation version cannot supply it.
  3. **`session_id` capture (`root_span("noob_run", session_id=...)`) was validated in Task 2's
     code review but not re-observed in a real corpus trace** — not a defect, just not
     independently re-confirmed here.

## Handoff match ratios

**Two different metrics, by design, per pair type — see "Why fan-out needs a different metric"
below for the reasoning; both are pre-registered before this table was populated by reading the
first ratio.**

| Trace | Pair | Metric | Ratio | ≥0.70? |
|---|---|---|---|---|
| run-1-todo | ba → sa | forward | 100.00% | ✅ |
| run-1-todo | sa → architect | forward | 100.00% | ✅ |
| run-2-bookmarks | ba → sa | forward | 100.00% | ✅ |
| run-2-bookmarks | sa → architect | forward | 100.00% | ✅ |
| run-3-wordcount | ba → sa | forward | 100.00% | ✅ |
| run-3-wordcount | sa → architect | forward | 100.00% | ✅ |
| run-1-todo | architect → file_generator (index.html) | inverse | 78.91% | ✅ |
| run-1-todo | architect → file_generator (style.css) | inverse | 68.16% | ❌ |
| run-1-todo | architect → file_generator (README.md) | inverse | 65.74% | ❌ |
| run-1-todo | architect → file_generator (.gitignore) | inverse | 0.00% | ❌ |
| run-1-todo | architect → file_generator (app.js) | inverse | 68.88% | ❌ |
| run-2-bookmarks | architect → file_generator (database.py) | inverse | 40.61% | ❌ |
| run-2-bookmarks | architect → file_generator (models.py) | inverse | 69.05% | ❌ |
| run-2-bookmarks | architect → file_generator (crud.py) | inverse | 74.04% | ✅ |
| run-2-bookmarks | architect → file_generator (search.py) | inverse | 39.62% | ❌ |
| run-2-bookmarks | architect → file_generator (app.py) | inverse | 36.09% | ❌ |
| run-2-bookmarks | architect → file_generator (requirements.txt) | inverse | 0.00% | ❌ |
| run-2-bookmarks | architect → file_generator (.gitignore) | inverse | 0.00% | ❌ |
| run-2-bookmarks | architect → file_generator (README.md) | inverse | 0.00% | ❌ |
| run-3-wordcount | architect → file_generator (word_counter.py) | inverse | 53.03% | ❌ |
| run-3-wordcount | architect → file_generator (main.py) | inverse | 32.11% | ❌ |
| run-3-wordcount | architect → file_generator (README.md) | inverse | 58.89% | ❌ |
| run-3-wordcount | architect → file_generator (stopwords.py) | inverse | 0.00% | ❌ |
| run-3-wordcount | architect → file_generator (.gitignore, call 1) | inverse | 0.00% | ❌ |
| run-3-wordcount | architect → file_generator (.gitignore, call 2) | inverse | 0.00% | ❌ |

**Pairs meeting the ≥0.70 bar: 8 / 25 identified pairs (32.0%).**

Supplementary (not the official rule, computed for context — see below): a third, *stronger*
metric was also tried for the fan-out pairs, comparing each generator's prompt directly against
its own `file_manifest[path]` JSON entry (Architect's output is valid structured JSON — parsed
successfully in all three runs). That "direct" metric scores **6/19 (31.6%)** of fan-out pairs
≥0.70 — comparable to the inverse metric's fan-out rate, not meaningfully better. Both
supplementary numbers point the same direction as the official one.

### Why fan-out needs a different metric (rule for D2, "loss per-recipient")

The plan's original `compare_handoff.py` metric (`completion(source)` vs `prompt(target)`,
ratio over `len(completion)`) is correct for **linear** handoffs (one producer, one consumer:
ba→sa, sa→architect) but structurally wrong for **fan-out** handoffs (one producer, N
consumers: architect→file_generator×N). Architect's JSON output legitimately covers *every*
file; any single `file_generator` call is only supposed to receive a *slice* of it. Measuring
"how much of architect's *entire* output appears in *this one* file's prompt" mechanically
caps the achievable ratio near `1/N` and would call a perfectly-functioning slice a failure.

**The fix, verified on real data:** for fan-out pairs, measure recall over the *recipient's*
carried content, not the *producer's* full output. Concretely: strip each generator prompt of
whatever text is shared verbatim with its **sibling** generator prompts in the same run (that
shared text is the generator's own prompt template/boilerplate — confirmed empirically: in
run-1's `app.js` example, 4,920 of 5,161 prompt chars, 95.3%, were shared-with-siblings
boilerplate; the "variable part" was only 241 chars). Then measure how much of that
file-specific *variable part* is covered by matching blocks from architect's completion. This
is what `fanout_analysis.py`'s "inverse" column computes.

**Rule for Week 2+ (D2, loss-per-recipient):** when a producer's output legitimately fans out to
multiple consumers (one-to-many), do not measure recall against the producer's full output —
strip the consumer-side template shared across sibling recipients first, then measure recall of
that *recipient-specific residual* against the producer's output. The plain producer→consumer
metric is only valid for one-to-one (linear) handoffs.

### Worked example: what's on each side of the uncovered gap (run-1, `app.js`)

Chosen because it is close to but below the bar (68.88% inverse) — an instructive near-miss,
not a cherry-picked pass or a cherry-picked total failure.

- **Generator prompt total: 5,161 chars.** Of that, siblings-stripping identified **4,920 chars
  (95.3%) as shared boilerplate** — the BA document (full text, verbatim), the SA document (full
  text, verbatim), and a "Full Project Interface Reference" block that lists **every** file's
  `exports`/`imports`, not just the target file's. This is why the plain forward metric measured
  only 14.27%: it's comparing architect's ~2.4KB completion against a ~5.2KB prompt that is
  >95% *other* content (BA/SA carryover + all-files reference), not architect-specific content
  for this one file.
- **Variable part (this file's residual, 241 chars) — what's covered by architect:** the file's
  `description`/`exports`/`imports` values, reformatted from architect's JSON into prose. Real
  quote from architect's `file_manifest` entry: `{"path": "app.js", "description": "Core
  application logic for task management, localStorage sync, and event handling", "exports":
  "none", "imports": "from index.html DOM: #new-task, .task-list, buttons[data-action], task
  items[data-id]"}`.
- **Variable part — what's NOT covered by architect (75 chars):** ` ← THIS FILE`, `app.js`,
  `  Description: `, `Generate the complete file content now:` — these are the generator
  prompt's own template markers and section labels, not lost architect content. In other words:
  the *entire* uncovered residual for this file is prompt scaffolding, not evidence of dropped
  architect content. The 31.12% "loss" the inverse metric reports is mostly measurement
  granularity (short field values like `"none"` fall under the 50-char block-size floor) rather
  than real content loss.
- **Architect's full completion — what's NOT covered by this one file's variable part (2,203 of
  2,369 chars, 93%):** `target_stack`, `stack_justification`, the full `arch_plan` prose/diagram,
  and — expectedly — every *other* file's `file_manifest` entry. This is exactly what the
  fan-out structure predicts: one file's slice cannot and should not cover the whole plan.

## Boilerplate observation

**Yes, large and quantified, matching spec §4.3's assumption.** The clearest evidence is the
95.3% boilerplate share measured above for `app.js`'s generator prompt (4,920 of 5,161 chars),
consistent across every `file_generator` call within a run (the BA doc, SA doc, and full
project interface reference are identical, verbatim, in every sibling prompt for a given run —
that's precisely what `strip_shared_blocks()` detects and removes). This is a strong, direct,
measured confirmation that Suppression's "> K events" frequency-based approach (spec §4.3) has
real signal to work with: the same large blocks repeat identically across N sibling prompts in
a single run.

## Go/no-go (preliminary draft — superseded by Verification below)

**Draft decision at first pass: NO-GO** — per the fixed threshold (≥80% of pairs ≥0.70 ratio,
using forward for linear pairs and inverse for fan-out pairs, both fixed before this data was
collected): **8/25 pairs (32.0%) met the bar — far short of the 80% requirement.**

**Draft reasoning:** Linear handoffs (ba→sa, sa→architect) are flawlessly deterministic — 6/6
pairs at 100.00%. But linear pairs are only 6 of 25 identified handoffs; the majority (19/25) are
the fan-out architect→file_generator pattern, and even under the metric specifically constructed
to give that pattern a fair chance (stripping shared boilerplate before measuring recall), only
2/19 (10.5%) cleared 0.70.

**This draft turned out to be measuring the wrong thing for the fan-out case — see Verification.**
It is left in place, struck through in spirit but not in text, because the *investigation that
overturned it* is itself part of this week's evidence: a plausible-looking, carefully-constructed
character-diff metric produced a confidently wrong answer, and only reading the producer's actual
source code caught it. That is a finding in its own right about how NOT to build the extraction
detector — see "Requirement for Week 2" in Verification below.

## Verification

Three checks, run against the draft NO-GO before finalizing it, per instruction not to accept a
character-diff-only verdict on the fan-out pattern without first checking whether NoOB's own code
assembles the generator prompt programmatically from Architect's structured fields.

### 1. How `file_generator_node`'s prompt is actually built (source, not inference)

`graph.py:47-53` (the `Send()` call that fans `architect_node`'s output out to each
`file_generator_node` invocation):

```python
Send(
    "file_generator_node",
    {
        ...
        "description": entry["description"],
        "exports": entry.get("exports", "none"),
        "imports": entry.get("imports", "none"),
        ...
    },
)
```

`developer.py:358-376` (`_generate_file`, non-fix-mode prompt construction):

```python
messages = [
    SystemMessage(content=_build_system_prompt(stack_cat, path)),
    HumanMessage(
        content=(
            f"Stack: {task['target_stack']}\n\n"
            + (f"Business Requirements ...:\n{brd_doc}\n\n" if brd_doc else "")
            + (f"Technical Specification:\n{tech_spec}\n\n" if tech_spec else "")
            + f"{interface_ref}\n\n"
            f"Architecture Plan (summary):\n{arch_plan}\n\n"
            f"File to generate:\n"
            f"  Path: {path}\n"
            f"  Description: {task['description']}\n"
            f"  This file's exports: {task.get('exports', 'none')}\n"
            f"  This file's imports: {task.get('imports', 'none')}\n\n"
            "Generate the complete file content now:"
        )
    ),
]
```

`graph_utils.py:107-119` (`build_interface_reference`, called to produce `interface_ref` above):

```python
def build_interface_reference(contracts, current_path, header="=== Full Project Interface Reference ==="):
    if not contracts:
        return ""
    lines = [header]
    for path, contract in contracts.items():
        marker = " ← THIS FILE" if path == current_path else ""
        lines.append(f"  {path}: {contract}{marker}")
    return "\n".join(lines)
```

**There is no LLM call anywhere in this path.** `entry["description"]`/`entry.get("exports")`/
`entry.get("imports")` are parsed directly out of architect's own JSON response
(`architect.py:197,258,435`, `parsed["file_manifest"]`) and threaded through as plain Python
dict values, f-string-interpolated verbatim into both the per-file "File to generate:" block and
the all-files "Full Project Interface Reference" block. `arch_plan` is the same story — truncated
to 2000 chars, never rephrased.

**Empirical confirmation, decoded values not raw text** (per instruction — checked field-by-field
containment, not text-diff): across all 19 fan-out calls in the corpus, for every non-empty,
non-`"none"` `description`/`exports`/`imports` field in Architect's parsed `file_manifest`,
**37/37 (100%)** are present as an exact substring in that file's generator prompt.

### 2. Block-size threshold sensitivity (the inverse/variable-part metric only)

| `min_block_size` | Fan-out pairs passing ≥0.70 | Pass rate |
|---|---|---|
| 50 (original) | 2/19 | 10.5% |
| 30 | 5/19 | 26.3% |
| 20 | 9/19 | 47.4% |

Pass rate roughly quadruples between 50 and 20 chars. This is the smoking gun for why the
draft metric disagreed with the field-level check: `description`/`exports`/`imports` values are
individually often shorter than 50 characters (e.g. a 35-char export list) — a **100%-faithful,
byte-for-byte copy of a short field registers as zero match** once it falls under the block-size
floor. The SequenceMatcher-based ratio is not measuring "how much content survived," it's
measuring "how much content survived *and exceeded an arbitrary length floor*" — a real
methodological flaw in the paper-prototype's metric, not a property of the data.

### 3. What's actually in the uncovered residual — one worked example, with quotes (run-1, `app.js`)

Same case examined in the original draft (68.88% inverse at threshold=50), reinterpreted now that
the mechanism is known. Variable part after stripping siblings-shared boilerplate: 241 chars.
Architect-covered (verbatim field values): 166 chars. **Uncovered: 75 chars — verified, by
reading the source above, to be 100% NoOB's own static template text, not paraphrased content and
not SA-state leakage:**

```
 ← THIS FILEapp.js
  Description: 

Generate the complete file content now:
```

- `" ← THIS FILE"` — literal string from `graph_utils.py:117`'s `marker` variable.
- `"app.js\n  Description: "` — the path/label boilerplate from `developer.py`'s f-string
  template (`f"  Path: {path}\n  Description: {task['description']}\n"`) — the field VALUE that
  follows `"Description: "` (`"Core application logic for task management, localStorage sync,
  and event handling"`) *is* in the covered 166 chars; only the literal label word survives as
  "uncovered" because SequenceMatcher's block boundary falls at the `\n` between them.
- `"Generate the complete file content now:"` — the closing instruction, `developer.py:373`,
  identical in every call regardless of file or project — hardcoded NoOB template, not
  content-bearing.

**Zero SA-state leakage into this residual either** — SA's `tech_spec` is a separate, much
larger, verbatim block (truncated to 1500 chars) that appears identically in every sibling
generator prompt within the run, so `strip_shared_blocks()` correctly classifies it as
run-level boilerplate (real content, faithfully carried, just not part of *this file's*
variable-part computation by construction — it would show up if the "linear-pair" forward
metric were run against it, and that metric already confirmed 100% verbatim carrying for
BA→SA and SA→Architect).

### Revised verdict: **GO — with structured-field extraction, not generic text-diff extraction**

The draft NO-GO measured the wrong mechanism for the fan-out case. Architect's structured JSON
output reaches `file_generator_node` through plain Python field access and string
interpolation — there is no LLM rephrasing step between the two nodes. Verified two ways: (a)
reading the actual source path end-to-end (Verification §1) and (b) a 100% (37/37) field-level
exact-substring check across every fan-out call in the corpus. The one concrete example inspected
in full (§3) shows the entire uncovered residual is NoOB's own static prompt scaffolding, not
lost or reworded Architect content.

**This changes the requirement placed on Week 2's extraction design, not just the go/no-go
label:** deterministic extraction is not merely feasible for this handoff pattern — it is the
*correct* representation of the data, because the pipeline already carries state as structured
JSON internally. **Extraction must be structure-aware** (parse the producer's JSON/state fields,
check field-level containment against consumer prompts) rather than generic character-diff. A
generic text-diff approach — including this week's own paper-prototype `compare_handoff.py` —
systematically undercounts true fidelity for exactly the reason §2 demonstrates: individually
short, individually-faithful fields fall below any reasonable block-size floor. Linear pairs
(ba→sa, sa→architect) don't need this refinement — whole-document forward matching already
measured them at 100% — but fan-out pairs do.

**Scope note — do not over-generalize:** this verification covers `architect→file_generator`
specifically, the one fan-out pattern actually present in this corpus, via direct code reading of
that one path. It has **not** been verified for other transitions that may or may not follow the
same programmatic-passthrough design — `reflect_node`'s fix-mode handoff to `file_generator_node`
(`FIX_MODE_PROMPT` branch in `developer.py`, lines 325-357, not inspected here),
`qa_node`→`code_fixer_node` (never observed in this corpus at all — see Corpus limitations),
or `memory_node`'s cross-session retrieval. Week 2 should confirm each new handoff shape's actual
assembly code before assuming this pattern generalizes, exactly as this verification did for
`architect→file_generator` — that is the reusable methodology this week produced, arguably more
valuable than either single number.

## Corpus limitations (read before citing any number above)

- **2 of 3 traces are incomplete.** `run-2-bookmarks` and `run-3-wordcount` both hit the
  1800s `pipeline_timeout_seconds` ceiling during `test_writer_node`, before `reflect_node`,
  `qa_node`, `code_fixer_node`, `output_node`, or `memory_node` ever ran. Only `run-1-todo`
  reached `output_node`. This corpus has **zero** examples of `qa_node`→`code_fixer_node`
  or `code_fixer_node`→`qa_node` handoffs, and only one example each of `reflect_node`,
  `qa_node`, `output_node`, `memory_node` involvement. Any claim in this document about
  those stages rests on a single data point or none at all.
- **NVIDIA's token-usage telemetry (`gen_ai.usage.*`) is not trustworthy for this model/
  endpoint.** `run-1-todo`'s trace reports `gen_ai.usage.total_tokens` summing to 6.23M
  across 12 calls, with one individual span reporting `output_tokens=1,179,015` —
  impossible under the pipeline's own `max_tokens=16384` cap. No cost or throughput
  conclusions should be drawn from these fields; if real token/cost accounting is needed,
  it must come from a different source.
- **`reasoning_content` is not captured** (see Instrumentation section) — any future
  analysis of "what the model actually reasoned through" cannot be reconstructed from
  this corpus.
- **One clear generation anomaly**, noted but not investigated further: `run-3-wordcount`'s
  `.gitignore` file generation took ~11.7 minutes and returned 23,977 chars — grossly
  oversized for a `.gitignore`, and the trace shows *two* separate `file_generator` LLM
  calls both targeting `.gitignore` (see the two `.gitignore` rows in the Handoff table).
  Left as an open question, not folded into any ratio above beyond appearing as two
  (both 0%, "no content to carry" per the minimal manifest entry) fan-out rows.
- **Run 4 (the deliberately-harder idea meant to exercise `code_fixer_node`) was not run.**
  Deferred pending this findings document, per instruction — see Implications below.

## Implications for Week 2 plan

- [x] **Does the Event schema (spec §3.1) need any field not currently captured?** Yes —
      see Instrumentation gap #1 (span-nesting/agent-derivation) and #2 (`reasoning_content`
      absence). Neither is a missing *field* per se, but both are parsing-logic assumptions
      that would silently produce wrong `Event.agent` values or silently omit reasoning
      content if implemented naively against the smoke-test-only nesting model.
- [x] **Does Suppression's frequency threshold (spec §4.3, "> K событий") look plausible
      given how much boilerplate was observed repeating across nodes?** Yes, strongly —
      95.3% of one real generator prompt was boilerplate shared verbatim across sibling
      calls in the same run; this is exactly the repeated-block signal Suppression is
      designed to exploit.
- [x] **Any semconv/version-matrix surprises to fold into the Week 2 parser task?** Yes —
      the parser must branch on instrumentation-library version (see `otel-attributes.md`'s
      version matrix, currently one row: `0.62.1` → consolidated JSON, not indexed
      attributes) and must not assume the 3-level smoke-test nesting holds in a compiled
      LangGraph pipeline (see Instrumentation gap #1).
- [x] **GO (per Verification): deterministic extraction proceeds, but spec §4's extraction
      design must be structure-aware, not generic-text-diff.** Concretely, Week 2's extraction
      task needs two code paths, not a hybrid of deterministic-vs-probabilistic: (1) linear
      producer→single-consumer handoffs (ba→sa, sa→architect) — whole-document forward match,
      already 100% reliable, cheap; (2) fan-out producer→many-consumer handoffs
      (architect→file_generator, confirmed; other fan-out shapes unconfirmed, see Verification
      §"Scope note") — parse the producer's structured output, extract the fields the consumer's
      prompt-assembly code actually threads through (read that code first, per this week's
      methodology), and check field-level containment. An LLM-judge fallback is not established
      as *necessary* by this week's evidence — it may still be worth having for handoff shapes
      Week 2 discovers are genuinely free-text-paraphrased, but that has not been demonstrated
      for anything in this corpus. Do not default to LLM-judge before checking whether the
      producer→consumer path is source-code-traceable the way `architect→file_generator` was.
- [ ] **Run 4 / `code_fixer_node` evidence gap:** still not resolved this week — deliberately
      not run, per instruction. Since the verdict is now GO, the priority shifts: Week 2 should
      confirm, by reading `graph.py`'s `qa_node`→`code_fixer_node` `Send()` construction and
      `developer.py`'s `FIX_MODE_PROMPT` branch (same methodology as this Verification section),
      whether that handoff is *also* programmatic field-passthrough before assuming it needs
      LLM-judge treatment. A 4th real trace remains useful for confirming this in practice, but
      is no longer gating a go/no-go decision — it can be scheduled alongside Week 2's model
      question (NVIDIA nemotron's reasoning-token overhead, possibly a different model/key).
