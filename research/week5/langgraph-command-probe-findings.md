# §1.8 decisive probe — does a first-class addressed handoff emit a traceable transfer event?

**Question (binary):** LangGraph's `Command(goto="B", update={...})` is an *explicit
addressed* control transfer, not a shared-state write. Does the same
instrumentation that produced Corpus v1 record it **as an event/attribute in the
trace** — the analog of the `branch:to:` / `__pregel_push` signals we already
read — distinguishable from fan-out and state writes? And is the transferred
payload visible for D2 to analyze?

**Verdict: YES, it emits.** §1.8's hypothesis resolves toward *narrowing*, not
toward an ecosystem-empty conclusion: star constructions give no addressed
signal, first-class-handoff constructions do.

## Method (measurement stand, not a demo)

`research/week5/langgraph_command_probe.py`. Three plain nodes, each handing
control to the next **only** through `Command(goto=..., update={...})` — no
`add_edge` between them, so the transition is the addressed handoff under test.
No LLM (routing is pure Pregel) → zero spend, no API key touched.

Instrumentation is verbatim the Corpus-v1 stack: **langgraph 1.0.10 +
`opentelemetry-instrumentation-langchain` 0.62.1** (`LangchainInstrumentor`,
scope confirmed on every span). The only thing swapped from NoOB's `tracing.py`
is the exporter — a file exporter writing the **same OTLP/JSON shape** a
collector produces (protojson of `ExportTraceServiceRequest`, JSONL), so the
`schema_v1` parse question is apples-to-apples and **no Docker/collector** is
needed. Reproduce:

```
"/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_command_probe.py
```

grep-gate (secret-shape scan) on the output trace: **clean** (no LLM, no key in
scope anyway).

## Trace structure by eye (7 spans)

```
invoke_agent LangGraph                (root; gen_ai.workflow.nodes / .edges)
└── LangGraph.workflow
    ├── execute_task node_a           traceloop.…langgraph_triggers=['branch:to:node_a']
    │   │                             traceloop.…langgraph_path=['__pregel_pull','node_a']
    │   │                             gen_ai.task.output = {"update":{"payload":"HANDOFF_A_TO_B::…alpha", …}}
    │   └── goto node_b               ← ADDRESSED TRANSFER, its own span
    │                                   gen_ai.operation.name        = goto
    │                                   langgraph.command.source_node = node_a
    │                                   langgraph.command.goto_node   = node_b
    ├── execute_task node_b           gen_ai.task.input = {"inputs":{"payload":"HANDOFF_A_TO_B::…alpha", …}}
    │   └── goto node_c                 langgraph.command.source_node=node_b, goto_node=node_c
    └── execute_task node_c
```

## The three sub-answers

**1. Addressed transfer as an event? — YES, and cleaner than what we read today.**
`Command(goto=)` produces a dedicated `goto` span (scope
`opentelemetry.instrumentation.langchain 0.62.1`) carrying
`langgraph.command.source_node` **and** `langgraph.command.goto_node` — *who*
handed control to *whom*, named explicitly, unambiguous. This is strictly
richer than NoOB's `branch:to:` / `__pregel_pull` (which still appear, on the
`execute_task` span, describing how the node was *pulled* — not the Command).
Decisive point: **the same 0.62.1 instrumentation emits this span only because
the app used `Command(goto=)`.** NoOB's `add_edge`/`conditional_edges` (star)
never produced it. The signal is gated on the framework *construction*, not the
framework identity.

**NoOB's construction, verified in code (not asserted).** NoOB and this stand
are BOTH LangGraph 1.0.10. NoOB is written star-style:
`StateGraph(ProjectState)` with static topology via `add_edge` / `add_conditional_edges`
(`src/project_noob/graph.py:158-210`: `add_edge(START,"ba_node")`,
`add_edge("ba_node","sa_node")`, `add_edge("sa_node","architect_node")`,
conditional edges for the reflect/qa loops) over one shared `ProjectState`
TypedDict (`src/project_noob/state.py:20`) — and **zero `Command` / `goto=`**
anywhere in `src/` (grep confirmed). The stand uses `Command(goto=..., update=...)`
and nothing else. Same framework, same instrumentation, opposite traceability:
the difference is entirely the transfer style. §1.8 is therefore a property of
the architectural *pattern* (addressed transfer vs shared state), a developer
choice — not of the framework.

**2. Transferred payload visible? — YES, correlatable to the addressed edge.**
The `goto` span carries the *addressing* (source→target); the *content* is on
the `execute_task` spans: `node_a`'s output `update.payload =
"HANDOFF_A_TO_B::…alpha"` equals `node_b`'s input `payload`. So D2 has both what
was addressed to whom (goto span) and what content crossed (task in/out) — it
could measure loss on exactly the right pair without payload-overlap guessing.

**3. `schema_v1` parse? — 0 events; a new version-matrix row is needed.**
`parse_trace_file` runs clean (0 skipped) but yields **0 events**, because the
parser is LLM-call-centric (`schema_v1.py:114,147`): it emits an event only for
spans matching `^execute_task (\S+)_node$` **and** carrying
`gen_ai.{input,output}.messages`. This no-LLM Command trace has task spans named
`execute_task node_a` (no `_node` suffix) with state dumps in `gen_ai.task.input`,
not LLM messages — and the `goto` spans are not read at all. **The addressed
signal is present in the trace; it is simply not yet wired into the parser.**
Ingesting it needs a new schema row that (a) reads `goto` spans as
addressed-handoff edges (`source_node`→`goto_node`) and (b) treats
`execute_task` task spans as events from `gen_ai.task.input/output` even without
LLM messages.

## What the verdict does and does not settle

**Settles (§1.8):** first-class-handoff frameworks *do* emit the addressed
transfer as a traceable event. The three star constructions (NoOB, CrewAI ×2)
not emitting it is a property of **shared-state construction**, not of the
ecosystem. **D2's domain is non-empty:** on LangGraph-with-`Command`, the
handoff — the signal D2 exists to analyze — is a real event. §1.8 narrows from
"maybe the ecosystem produces no input" to "star constructions produce no
addressed signal; addressed constructions produce a clean one."

**Does NOT settle:** the *size* of the addressed subclass across the ecosystem
(OpenAI Swarm still unchecked — but the binary question "do first-class-handoff
frameworks emit it" is now answered YES by one clear case). And it does **not**
by itself produce a killer-demo: `Command(goto=)` satisfies only condition **4**
of the D2 domain hierarchy (§1.8, transfer recoverable — here as an event, not
even needing reconstruction). Conditions **1** (downstream keeps an uncorrupted
reference, §1.5) and **2** (loss is lexical/structural, §1.6) still must hold,
and organic loss still does not occur (§1.6) — so a demo here would still be a
**labeled injection** (§6) on a substrate where the handoff is finally a
first-class event, not an organic accident.

## Consequence

Task 3.4 (the `--deep` judge gate) **revives**: a LangGraph-`Command` graph is
the first checked substrate where the corrupted handoff is an addressed,
traceable event with visible payload — the honest place to inject a labeled cut
(§6), have a downstream node hold the reference (§1.5), and ask the judge to
attribute the failure. The OpenAI Swarm check (§1.8 next-step, candidate 2)
becomes optional confirmation, not a blocker: candidate 1 already answered the
binary question.

---

# Part 2 — addressed injection stand: does Perpetrator read the loss?

`research/week5/langgraph_chain_inject.py`. A three-node LangGraph chain
(`researcher_node → writer_node → checker_node`) wired **only** through
`Command(goto=..., update={draft})` — addressed handoff, not shared state. The
checker holds its 15-fact reference from its own node definition (§1.5, never
from upstream). A **labeled injection (§6)** cuts fact **F4** ("beryllium
prism") from the writer→checker addressed transfer: the writer HOLDS all 15 (its
input) and ADDRESSES only 14 to the checker, so the loss falls in the transfer —
the same shape as NoOB's FAULT_INJECT, but here the transfer is a traceable
event. No LLM: the cut is deterministic and `preserved()` gives exact ground
truth (§1.6 already showed nemotron drops nothing, so an LLM writer would only
add cost and paraphrase noise). grep-gate: clean.

## The loss is explicit in the trace (measured)

```
GOTO EDGE  researcher_node -> writer_node
GOTO EDGE  writer_node -> checker_node                       ← addressed lossy edge, its own event
execute_task writer_node:   IN draft 15/15 (F4=True)  ->  OUT draft 14/15 (F4=False)
execute_task checker_node:  IN draft 14/15 (F4=False)
```

The writer held 15 and addressed 14; the checker received 14 and genuinely
reported `FAIL missing=['F4']`. Ground truth is exact and deterministic: F4 gone,
the other 14 intact.

## Binary answers

**1. Does Perpetrator see the writer→checker handoff with F4 loss?**
NOT as-is: `parse_trace_file` → **0 events**, `extract_handoffs` → **0
handoffs**. The signal is fully present and machine-readable (goto edge +
`gen_ai.task.input/output` payloads above), but the current parser does not read
this shape.

**2. Parse `ChannelWrite<goto>` / need a new version-matrix row?**
**A new row is needed.** `schema_v1.detect()` keys on
`gen_ai.{input,output}.messages` (LLM spans) and `build_event` reads only those;
this addressed-transfer trace carries the payload on `execute_task` task spans
(`gen_ai.task.input/output`) and the addressing on `goto` spans
(`langgraph.command.source_node` / `.goto_node`) — neither is in schema_v1's
vocabulary. The new row would: (a) treat `execute_task <node>` task spans as
events, payload from `gen_ai.task.input/output`; (b) read `goto` spans as
explicit addressed edges (`source_node → goto_node`).

## Why this is a good result, not a wall

The addressed architecture makes the handoff+loss **explicit and clean**: the
transferred payload is exactly "what was addressed to B", free of B's own
reference material — no payload-overlap reconstruction (the star-framework
tactic, §1.8) and no reference-masking. Perpetrator does not fail to represent
it; it simply lacks the parser row for this schema shape. That is a bounded,
measurement-justified piece of ingest work — the first engine code the whole
five-week arc has warranted, and warranted BY a trace that exists, not by a
plan.

## Next: revive Task 3.4 on THIS trace

The precondition for the judge gate is now precise: write the new ingest row so
Perpetrator reads the addressed transfer → `extract_handoffs` reports
writer→checker at `fraction<1.0` with F4 as the lost content → D2 emits a
candidate (needs a checker-outcome signal too, as on CrewAI) → `--deep` judge
attributes the failure to the F4 loss. Ground truth (F4) is exact; the trace is
labeled injection (§6). This is the first end-to-end substrate where the §6
killer-demo is architecturally possible and honestly labeled.

---

# Part 3 — causal-attribution differential (Docker-404 discipline)

`research/week5/langgraph_differential.py`. A downstream FAIL proves nothing
about the injection unless a CONTROL run without it PASSES — the week-2 lesson
(QA "failed from the injection" but actually always failed on Docker-404).

```
CONTROL   (no injection, F4 delivered):  checker_raw = PASS missing=[]
INJECTION (F4 cut writer->checker):     checker_raw = FAIL missing=['F4']
differential (injection minus control): ['F4']
```

Control is silent; injection fails on exactly F4; the only variable is the cut.
**Causal attribution is CLEAN — not Docker-404** (there QA failed always; here
the checker fails only under injection).

**What this proves, and what it does NOT.** The checker is deterministic
`preserved()` — the anchor ground truth itself. So the clean differential proves
the INJECTION MECHANISM is causally clean (the cut removes exactly F4, control
delivers all 15). It does **not** prove a genuine agent fails from losing F4:
the checker is the measuring instrument, not a victim, and its output literally
names `F4` — which would hand the `--deep` judge the answer by string, defeating
the semantic test the judge exists for. A §6 agent-failure demo needs an LLM
checker whose natural-language failure does NOT name F4, plus this same
differential re-run live (the CrewAI LLM checker gave 7/10 background FAILs —
exactly the noise this differential catches).

## Status ledger (measured, not summarized)

| Claim | Status |
|---|---|
| Injection mechanism causally clean (control/injection differential) | **PROVEN** (deterministic) |
| Addressed handoff + F4 loss explicit in the trace | **PROVEN** (goto span + task payloads) |
| `schema_v1` reads this trace | **NO — 0 events**; new version-matrix row required |
| Perpetrator sees the loss via reconstruction | **NO — masked**, `fraction=1.000` (checker holds F4 in its §1.5 reference) |
| D2 emits a candidate on this trace | **NO** — follows from the two rows above |
| Genuine agent (LLM) failure from lost F4 | **NOT TESTED** — checker is deterministic == GT |
| `--deep` judge attributes the failure semantically | **BLOCKED** — no candidate exists to judge |

The substrate is finally right (domain conditions structurally present); the
engine cannot yet consume it. The judge has no input until the ingest row exists,
the addressed payload is read (unmasked), and a genuine agent failure is produced.
