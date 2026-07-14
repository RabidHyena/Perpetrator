# Canary check: does Extraction generalize beyond NoOB at all? (Week 3, Task 9)

## What this is

The single end-of-week generalization check, run once against `research/week3/canary/foreign_trace.json`
— a real CrewAI trace (`crew_app.py`, `Researcher`/`Writer` agents), held untouched since Task 1
specifically so it could never be used to tune any threshold. Not a calibration exercise: whatever
`extract_handoffs` produced with its established defaults is reported as-is, with no parameter
adjustment.

## Step 1: Parse

```
events: 2
skipped: 0
warnings: []
agents seen: []
```

Ingest parses the trace cleanly (`schema_v1`, same openllmetry schema row as NoOB). `agent`
derivation returns `None` for both events — confirmed in Task 1: CrewAI's span-naming doesn't
match `schema_v1`'s LangGraph-specific `_EXECUTE_TASK_RE` regex. Extraction's matching logic
(`prune_candidates`/`match_structured`/`match_text`) does not require `agent` to be set, so this
does not block the check.

## Identifying Researcher vs. Writer (since `agent` is `None` for both)

Inspected each event's `inputs`/`outputs` `Payload` content directly:

- Event `e9287c738e7d2cc9` (`t_start` 2026-07-14 06:14:10) — system message: `"You are Researcher.
  A researcher who writes terse, factual bullet points."`. Its output is exactly 3 bullet-point
  facts about the history of the compass (China/Han Dynasty, spread to Europe, modern evolution).
- Event `bd40afff75df4709` (`t_start` 2026-07-14 06:16:29, later) — system message: `"You are
  Writer. A writer who turns bullet points into flowing prose, preserving every fact."`. Its
  input's user message ends with a `"This is the context you're working with:"` section
  containing the **exact same 3 bullet points**, verbatim, as `e9287c738e7d2cc9`'s output.

This is direct, unambiguous confirmation of both the agent identity (system-prompt role
declaration) and the real handoff (research_task's output appears verbatim inside writing_task's
input, via CrewAI's `context=[research_task]`) — not an inference from `t_start` ordering alone,
though ordering is consistent with it (Researcher's event starts first).

So: `e9287c738e7d2cc9` = Researcher, `bd40afff75df4709` = Writer, and the one known real handoff is
Researcher → Writer.

## Step 2: `extract_handoffs(result.events)` — defaults, no overrides

Called with the exact Task 8 defaults (`depth_window=10, shingle_size=20, min_event_count=3,
text_min_block_size=20, text_similarity_threshold=0.5`) — verbatim output:

```
handoffs found: 1
  e9287c738e7d2cc9 -> bd40afff75df4709 mode=text confidence=0.90
```

`carried_content` is the full 3-bullet-point block; `loss_report.fraction_transferred = 1.0`,
`lost_fields = []`, `lost_sections = []`, `truncated_at_capture_involved = False`.

## Step 3: Was the one known real handoff found?

**Yes.** The single handoff Extraction found is exactly `e9287c738e7d2cc9 -> bd40afff75df4709`
(Researcher → Writer), the one and only real data-flow edge in this trace. Mode is `text` (not
`structured` — CrewAI's messages here aren't JSON payloads), confidence 0.90, with a measured
100% fraction-transferred (the entire researcher output reappears verbatim in the writer's input).
No other candidate pairs existed to produce a false positive (only 2 events total).

## Verdict

**Found.** Extraction, run with the exact defaults established over Tasks 3-8 against NoOB/LangGraph
traces and never touched for this check, correctly identified the one real handoff in a
completely different agent framework (CrewAI) that it had never seen before — confidence in
generalization beyond NoOB rises, worth a fuller cross-framework corpus in a later week. This is a
single 2-event trace, not a statistically powered sample (N=1 positive pair, 0 negative pairs, so
this says nothing about false-positive behavior in a larger or noisier CrewAI corpus), but as a
one-shot canary it is a clean pass: text-mode matching (structured-mode never fires here, since
neither payload is JSON) depends only on literal substring/block overlap between event payloads,
which is not LangGraph-specific machinery, and that is exactly what let it work here.
