# Extraction precision/recall baseline on Corpus v1 (Week 3, Task 8)

## Methodology

Manual ground-truth annotation, same evidence discipline as Week 1's `compare_handoff.py` /
`findings.md`: for each candidate `(from_event_agent, to_event_agent)` pair, decode both events'
JSON-parsed `Payload.messages` (never raw attribute text), diff `from` event's output against
`to` event's input with `difflib.SequenceMatcher` (min block 30 chars) to find the actual
overlapping content, then read the specific NoOB source file/line that explains *why* that
content does or does not flow between the two nodes. Every entry in
`research/week3/ground_truth_handoffs.json` cites the source evidence and, for most entries, a
concrete measured overlap percentage from direct inspection — not a guess.

Sample: 3 corpus traces, chosen for handoff-type diversity per the plan:

- `week2-run-1-todo.json` — clean run (`ba`→`sa`→`architect`→`file_generator` fan-out, plus
  `reflect`'s internal review→fix step).
- `week2-fix-4-wordcount-inject.json` — a positive-fix trace, the only one of the three with
  `qa`→`code_fixer`→`file_generator` (fix-mode) handoffs.
- `week2-run-9-recipe.json` — a second clean run, used for additional sibling `file_generator`
  negative sampling.

**Total annotated pairs: 17** (10 positive, 7 negative), roughly balanced — within the 15-25
target. Per-trace breakdown: run-1-todo 6 (4 pos / 2 neg), fix-4-wordcount-inject 6 (3 pos / 3
neg), run-9-recipe 5 (3 pos / 2 neg). (The run-9-recipe `file_generator→file_generator` entry's
`note` documents two independently-inspected sibling pairs — one CSS/HTML, one JS/JS — as
corroborating evidence for a single ground-truth row, not two separate rows.)

Positive pairs span 6 distinct agent-pair types: `ba→sa`, `sa→architect`, `architect→
file_generator` (fan-out), `reflect→reflect` (the review call's `issues_found` feeding the same
node's internal fix call — both attributed to agent `reflect` since they run inside one
`traced_node` span), `qa→code_fixer`, and `reflect→file_generator` (fix-mode issues injection —
distinct from `architect→file_generator`, only present in fix-mode).

Negative pairs are all *plausible-looking* candidates verified by inspection to have no direct
data-flow edge: sibling `file_generator` calls (3 instances, 2 traces — architect dispatches each
file independently via `Send()`, no sibling ever sees another sibling's generated content),
`ba→reflect` (2 instances — `reflect.py`'s review/fix prompts never reference `state['brd_doc']`),
and three `code_fixer`-prompt negatives in the fix-4 trace (`code_fixer→file_generator`,
`sa→code_fixer`, `architect→code_fixer` — `fixer.py`'s prompt-building code never touches
`tech_spec`/`arch_plan`, and in this trace `code_fixer`'s own LLM output was literally `[]`).
Several negatives showed a small (2-9%) *coincidental* text overlap traced to either a shared
static system-prompt template (`developer.py`'s `_STATIC_WEB_RULES` example CSS block) or
indirect two-hop mediation (e.g. `architect`'s contract values echoed inside generated code that
`code_fixer`/`reflect` later reads) — not a direct edge from the labelled source event's own
output. Both mechanisms are cited with file/line evidence in the `note` field.

## Measured result

Ran `python research/week3/measure_baseline.py` (via `perpetrator/.venv/Scripts/python.exe`,
since the ambient interpreter lacks `orjson`). Actual printed output:

```
TP=9 FP=0 FN=1
precision=1.000 recall=0.900
```

**Precision 1.000, recall 0.900 (indicative, N=10 positive / 7 negative annotated pairs; one
mislabeled or borderline pair would move either number by roughly 10-14 points at this small N —
see Scope below). This is a Week 4+ design input, not a marketing figure.**

## The one false negative, explained (not adjusted)

The single FN is `qa→code_fixer` in `week2-fix-4-wordcount-inject.json`. Root cause, verified by
direct inspection, not guessed:

- QA's interpret-call LLM output (event `fdbd0888ebc1fa7e`) was intended to be a JSON object
  `{"error_summary": ..., "report": ...}`, but the raw completion is **not valid JSON** —
  `json.loads()` on it fails (`Expecting ',' delimiter: line 3 column 205`). This is a real
  defect in the LLM's own output escaping, not a Perpetrator bug.
- Because of this, **two independent parsers fail the same way**: NoOB's own
  `tester.py` interpret-step `json.loads()` fails and falls back to
  `qa_report = docker_output` (a short, ~154-char generic Docker error string) instead of the
  intended multi-paragraph markdown report; and Perpetrator's ingest-time `_looks_like_json()`
  (`schema_v1.py`) also correctly detects the malformed JSON and sets `is_json=False` on that
  message.
- Consequence for Extraction: `match_structured` never runs (no JSON message on the source side),
  so it falls to `match_text`. `match_text` measures the fraction of the source event's *entire*
  output (here, the full 1852-char malformed-JSON blob, most of which — the elaborate report
  text — never actually reached `code_fixer`, because of the fallback above) that reappears in
  the target's input. Only the 154-char Docker-error substring genuinely transferred (confirmed
  present, exact match, by direct inspection) — about 8% of the source's total output length,
  well under the default `similarity_threshold=0.5`. `match_text` correctly declines to call an
  8%-of-whole-output overlap a handoff, even though the part that *did* transfer is a clean,
  unambiguous, substantial exact block.

This is analogous to Week 1's fan-out "block-size-floor" finding (a real transfer under-measured
by a threshold calibrated against the wrong denominator) — here the denominator problem is
*source completion length* rather than block size. It is reported as-is; thresholds were not
adjusted to make this specific sample pass, per instruction.

## Scope disclaimer — read before citing these numbers elsewhere

- **N=17 total pairs (10 positive / 7 negative) is a small, manually-verified sample, not an
  exhaustive check of Corpus v1.** It covers 3 of 14 corpus traces and 6 of the handoff types
  known to exist in NoOB's graph (`ba→sa`, `sa→architect`, `architect→file_generator`,
  `reflect→reflect`, `qa→code_fixer`, `reflect→file_generator`). It does not cover
  `memory_node`, `test_writer`'s upstream sources, the `architect` re-plan loop, or any
  handoff type absent from these 3 traces.
- **At this N, one mislabeled or ambiguous ground-truth pair moves precision or recall by
  roughly 10-14 percentage points** (1/10 on the recall side, 1/8-ish on the precision side) —
  coarser than the 4-7 point swing the plan anticipated at N=15-25, because only 10 pairs are
  positive-labeled and enter the recall denominator, and only 7 are negative-labeled and enter
  the precision denominator. Treat `precision=1.000` and `recall=0.900` as indicative, wide-margin
  numbers, not tight benchmarks.
- **The ground-truth schema is agent-level, not event-level**, matching `measure_baseline.py` as
  specified in the plan: a `(from_event_agent, to_event_agent)` label applies to *any* pair of
  events with those agent names in that trace. For self-referential pairs (`reflect→reflect`),
  this conflates the review-call and fix-call sub-roles under one agent label; for
  `file_generator→file_generator`, it means a false positive anywhere among all sibling pairs in
  a trace would count against precision, not just the one pair manually inspected. This is a
  known coarseness in the measurement, not a defect introduced here.
- **Precision 1.000 is not evidence of zero false positives across Corpus v1** — it means the 7
  manually-selected negative pairs in this sample produced no false positives. A larger or
  differently-sampled negative set could surface FPs this sample did not.
- If precision or recall is later found to be inflated or deflated by a labeling mistake, correct
  the ground-truth entry and re-run — do not adjust Extraction's thresholds to chase this
  specific sample's numbers.
