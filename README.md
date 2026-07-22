# Perpetrator

**Perpetrator reads OpenTelemetry GenAI traces of multi-agent LLM systems and makes two deterministic, human-checkable statements: *"this agent looped"* — and *"the failure's own text names `X`; `X` was first dropped at handoff `A -> B`"*.**

Both statements are facts about the trace: reproducible, no LLM involved, checkable by opening the same trace and reading the two payloads yourself. The analogy is `git blame` — used accurately: `git blame` names where a line came from, not who is guilty. So does this.

---

## See it work

Real `perp analyze` output — default path, no LLM, no network — on a real corpus trace: a LangGraph multi-agent coding pipeline with a deliberately injected fault. At the `sa -> architect` handoff, `architect` received an exact 463-character prefix of `sa`'s 1854-character output — a deterministic head-cut with no truncation marker (verified against the captured trace itself, not application logs: the ground-truth check in `datasets/noob-corpus-v1/measure_judge_top1.py` measures this trace's 463-char exact prefix; `verify_fault_inject.py` documents the same injection mechanism on a sibling trace of this corpus).

```bash
perp analyze datasets/noob-corpus-v1/week2-fix-4-wordcount-inject.json
```

The full render is 2,362 lines of evidence. `...` marks elided panels (two loop panels, thirty per-candidate evidence panels); every other line below is byte-identical to what the tool prints:

```
Loop findings (ranked, deterministic)
...
Corruption candidates (unranked set)
Failure fdbd0888ebc1fa7e (19 candidates)
Lost requirements (deterministic)
  cli.py               dropped on 11 handoff(s); first at sa -> architect
  stopwords.py         dropped on 11 handoff(s); first at sa -> architect
  processor.py         dropped on 9 handoff(s); first at sa -> architect
  exclude_stopwords    dropped on 8 handoff(s); first at architect -> file_generator
  process_text         dropped on 8 handoff(s); first at architect -> file_generator
...
Failure 4b9c0ef53b88a84c (11 candidates)
Lost requirements (deterministic)
  processor.py         dropped on 10 handoff(s); first at reflect -> file_generator
...
```

How to read that table: the failing QA event's own report complains about `cli.py`, `stopwords.py`, `processor.py` and a handful of function-level identifiers. Every file identifier the failure names was first dropped at `sa -> architect` — exactly the hop where the fault was injected. The two function identifiers that also appear in candidates' lost content first drop one hop downstream, at `architect -> file_generator`: they belong to a code excerpt that was itself derived from the already-truncated spec, lost together downstream of the original cut. (Identifiers the failure names but no candidate ever lost are correctly absent — the table only ever asserts an intersection it can point to.)

The statement is deliberately narrow. "First dropped at `sa -> architect`" is a fact you can verify by reading those two payloads in the trace; it is not a verdict that this hop *caused* the failure. Perpetrator lines the evidence up and tells you where to look first — the causal call stays yours, made with the payloads in front of you instead of 2,362 lines of undifferentiated trace.

---

## Quickstart

```bash
git clone https://github.com/RabidHyena/Perpetrator.git
cd Perpetrator/perpetrator
pip install -e .

perp analyze path/to/trace.json
```

That one command is everything shown above: loop detection, corruption candidates, lost-requirement tracing. The default path is fully offline — no LLM, no network, no API key, ever. `--json` and `--output <file>` are available for machine-readable / file output.

---

## The experimental extra: `--deep` LLM ranking

D2's corruption candidates are reported as an *unranked* evidence set — on the fix-4 trace above, 19 candidates for one failure. `--deep` asks an LLM judge to rank them by semantic relevance to the failure. It is opt-in (never runs by default, never touches the network unless asked) and it is labeled **experimental** in the output itself, because this project measured it and the measurement says so:

Three live runs on identical input (the fix-4 trace's 19-candidate group, default provider) produced three different verdicts — run 1: decisive, one top candidate; run 2: not decisive, a different top candidate; run 3: decisive, a third top candidate. The mechanism-verified injected candidate was never ranked in any of the three runs. And despite the prompt requiring every candidate be ranked, the judge returned 5, then 3, then 3 of the 19. The judge can produce a plausible causal narrative — the replay below is a genuinely good one — but on this project's own measurements it is not stable enough to report as anything firmer than an experiment.

What `--deep` output looks like — the recorded live verdict replayed through the real reporting path (the same replay pinned in [`perpetrator/tests/deep/test_chain_inject_verdict.py`](perpetrator/tests/deep/test_chain_inject_verdict.py)), on a demo trace whose failure is prose, not code:

```
Corruption candidates (unranked set)
[EXPERIMENTAL] Judge verdict for this run: decisive
Lost requirements (deterministic)
  Failure text names no identifiers to trace.
┌───────────────────────────────── [CANDIDATE] context_corruption ─────────────────────────────────┐
│ handoff: eqJFQeSBVN0= -> A7q1eZKnnSo=                                                            │
│ lost content: IV's optical path uses a beryllium prism                                           │
│ confidence: 0.82                                                                                 │
│ [EXPERIMENTAL] judge rank 1, relevance 1.00:                                                     │
│ The lost content explicitly states the material composition (beryllium) of a prism in the        │
│ optical path, directly addressing the missing information that caused the completeness failure.  │
│ ⚠ Semantic judgment by the LLM judge, not a deterministic fact.                                  │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

(That trace's `Failure text names no identifiers to trace.` line is the deterministic tracer being honest, not broken: the failure text describes a fictional device in prose — "the Kestrel Mk-IV's laser..." — and contains no snake_case or dotted-filename token to trace. See condition 5 below.)

To run it:

```bash
# nvidia is the default provider (see below for openai/anthropic/custom)
export NVIDIA_API_KEY=your-key-here
perp analyze path/to/trace.json --deep
```

`--deep`'s interface is provider-agnostic: `--judge-provider nvidia` (default) | `openai` | `anthropic` | any name plus `--judge-base-url` for a custom OpenAI-compatible endpoint (local vLLM, Ollama, Groq, Together, ...). The key always comes from the environment, never a flag — `--judge-key-env` names *which* env var to read, never the key itself; there is no `--api-key`-shaped flag, on purpose.

Everything above works from the plain `pip install -e .` — the default provider speaks the OpenAI wire protocol, so that SDK ships as a base dependency. Only Anthropic needs an extra, because it is the one provider you cannot reach without asking for it by name:

```bash
pip install -e ".[deep-anthropic]"
export ANTHROPIC_API_KEY=your-key-here
perp analyze path/to/trace.json --deep --judge-provider anthropic --judge-model <model>
```

**A scoped claim, not a hedge:** the provider-agnostic *interface* is a structural fact, proven with a mocked client. The judge's causal-reasoning *quality* is not established on any provider — the instability above was measured on the default (NVIDIA's nemotron). Picking any provider, including the default, means picking up an open question, not a settled one.

---

## What makes this different

Trace platforms (Langfuse, Arize Phoenix, AgentOps, LangSmith, ...) show you **what happened** — spans, execution graphs, cost, replay. None of them make a deterministic statement about a failure: which agent looped, or where the thing the failure complains about was first dropped. Perpetrator is a layer *on top* of that trace data, not a replacement for it: it doesn't collect, store, or dashboard anything.

| | Trace platforms | Perpetrator |
|---|---|---|
| Question | What happened? | Did an agent loop? Where was the identifier the failure names first dropped? |
| Output | Spans, timelines, cost | Two deterministic, human-checkable statements, with the evidence lined up — plus an unranked corruption-candidate set (LLM ranking optional and experimental) |
| Confidence | — | **Calibrated**, not uniform: loops (D1) and lost requirements are reported as fact — deterministic, reproducible. Corruption candidates (D2) are an unranked evidence set; the optional LLM ranking on top is tagged `[EXPERIMENTAL]` in the output itself. |
| Input | Your running system | The traces those platforms already collect |

---

## Where causal corruption analysis works — a scoped claim, not a hedge

Loop detection (D1) works on any OTel trace with GenAI semantic conventions. No framework assumptions.

Context-corruption analysis (D2) is deliberately scoped to where it has an actual subject. Five conditions, all measured, not assumed:

1. **A downstream consumer kept an uncorrupted reference.** If nobody did, the corruption is self-consistent — the code and the check were both built on the same truncated input, so nothing disagrees, and there is no failure to observe.
2. **The loss is lexical/structural, not purely semantic.** A deterministic check needs something with a canonical form to look for (an identifier, a code, a name) — paraphrased-away meaning has no anchor to detect.
3. **The transfer is traceable** — either addressed as its own event (e.g. LangGraph's `Command(goto=..., update=...)`) or reconstructable from the data itself.
4. **The cause among candidates is semantic**, which a deterministic ranking cannot resolve on its own. The experimental `--deep` judge is an attempt at exactly this, with the measured instability described above. The deterministic lost-requirements tracer answers a narrower question instead — not "which candidate caused the failure" but "where was the identifier the failure names first dropped" — and that narrower question it answers as fact.
5. **The failure is talkative** — its own text must name what went missing, in an identifier shape (snake_case, or a dotted filename). A failure that names nothing gives the tracer nothing: the chain_inject demo fixture above fails in prose about a fictional device and its lost-requirements section honestly prints `Failure text names no identifiers to trace.` This is condition 2 restated at the failure end of the chain — purely semantic loss with no canonical form remains out of reach.

This is the blueprint for where D2 has a subject at all, not a list of what's missing. Full derivation and measurements: `PERPETRATOR_SPEC.md` §1.5–§1.8.

**Framework scope, measured:** deep validation is on LangGraph — the NoOB corpus, 14 traces of a real multi-agent coding pipeline, including the injected-fault demo trace above. Extraction was additionally confirmed once on a CrewAI trace pair (week 3, recorded in project history; that trace is no longer in the repo). Hooking up a new framework: if it emits standard `gen_ai.task.status` span attributes, outcome recognition works out of the box; otherwise it takes one *outcome-policy* function that recognizes that system's own failure marker — ~40 lines; two exist as examples in [`perpetrator/src/perpetrator/adapters/`](perpetrator/src/perpetrator/adapters/).

---

## How it works

```
traces (OTLP GenAI JSON)
        │
        ▼
 ┌────────┐  ┌────────────┐  ┌─────────────┐  ┌───────────────┐  ┌───────────┐  ┌──────────┐
 │ Ingest │─▶│ Extraction │─▶│ Suppression │─▶│ Graph Builder │─▶│ Detectors │─▶│ Reporter │
 └────────┘  └────────────┘  └─────────────┘  └───────────────┘  └───────────┘  └──────────┘
              recovers          separates          confidence-       hypotheses    CLI · JSON
              handed-off        template            weighted          + merge       (terminal
              content from      boilerplate         edges                          + machine-
              prompt wrappers   from signal                                        readable)
```

Detectors and lost-requirements tracing run deterministically on the default path. The optional `--deep` judge sits between detection and reporting, ranking D2's candidates by semantic relevance to the observed failure — never on the default path, never called without `--deep`, and explicitly experimental (see above). Full architecture, corpus measurements, and the reasoning behind every scoping decision above: [`PERPETRATOR_SPEC.md`](PERPETRATOR_SPEC.md).

---

Debt that was measured and consciously left open — unwired APIs, fields with no producer, tests weaker than their names suggest — is written down in [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) rather than left for a reader to discover.

---

## Built the hard way

Three real bugs in shared detector logic were found and fixed while building this, not smoothed over: two encoding-symmetry bugs in the content matcher (`38d6588`, `8dfef5b`) and a blind spot in corruption detection for the case where a handoff's recipient is itself the failure (`92edc1d`). All three were dormant for weeks — the test corpus never happened to exercise that code path — and all three were caught by the project's own golden-snapshot regression discipline before they shipped, not found in production. Full history in `PERPETRATOR_SPEC.md`'s changelog.
