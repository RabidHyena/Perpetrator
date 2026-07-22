# Perpetrator

**Perpetrator finds the *cause* of failures in multi-agent LLM systems: loops (deterministically) and context corruption (semantically, in a proven domain).**

*"git blame for multi-agent systems."*

---

## See it work

Real `perp analyze --deep` output on an actual trace — a multi-agent LangGraph pipeline where one agent's handoff silently dropped a technical detail, and a downstream completeness check failed because of it:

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

The "Lost requirements" line above is honest, not a gap: this demo trace's failure text describes a physical device in prose ("the Kestrel Mk-IV's laser..."), not code -- Perpetrator's deterministic identifier tracing (snake_case names, dotted filenames) finds nothing to name here. On a real multi-agent coding trace it names the dropped identifier directly, e.g. `stopwords.py dropped on 11 handoff(s); first at sa -> architect` (measured on this project's own injected-failure corpus, `perpetrator/tests/detectors/test_lost_requirements.py`).

This trace is a deliberately injected failure with a known ground truth, verified by differential testing: an identical pipeline run twice, only the injected cut varies — the control run passes, the injection run fails on exactly the cut fact and nothing else. Real production failures aren't staged this cleanly, but this is exactly how Perpetrator explains one when it finds it.

---

## Quickstart

```bash
git clone https://github.com/RabidHyena/Perpetrator.git
cd Perpetrator/perpetrator
pip install -e .

perp analyze path/to/trace.json
```

```
Corruption candidates (unranked set)
Lost requirements (deterministic)
  Failure text names no identifiers to trace.
┌───────────────────────────────── [CANDIDATE] context_corruption ─────────────────────────────────┐
│ handoff: eqJFQeSBVN0= -> A7q1eZKnnSo=                                                            │
│ lost content: IV's optical path uses a beryllium prism                                           │
│ confidence: 0.82                                                                                 │
│ ⚠ --deep (optional LLM ranking) was not run.                                                     │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

For the causal explanation above (the LLM judge, opt-in — never runs by default, never touches the network unless asked):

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

**A scoped claim, not a hedge:** the judge's causal-reasoning quality is validated on exactly one model — NVIDIA's nemotron, the default, via a differential test against a known ground truth, replayed in [`perpetrator/tests/deep/test_chain_inject_verdict.py`](perpetrator/tests/deep/test_chain_inject_verdict.py). The provider-agnostic interface is a structural fact, proven with a mocked client — not a claim that another provider's judgment is equally good. That is currently unmeasured; picking a different provider means picking that up as an open question, not a settled one.

`--json` and `--output <file>` are also available for machine-readable / file output.

---

## What makes this different

Trace platforms (Langfuse, Arize Phoenix, AgentOps, LangSmith, ...) answer **"what happened?"** — they show you spans, execution graphs, cost, replay. None of them answer **"why?"** — none build a causal chain across agents. Perpetrator is a layer *on top* of that trace data, not a replacement for it: it doesn't collect, store, or dashboard anything.

| | Trace platforms | Perpetrator |
|---|---|---|
| Question | What happened? | Why did it fail? |
| Output | Spans, timelines, cost | A causal chain, with evidence |
| Confidence | — | **Calibrated**, not uniform: loops (D1) are reported as fact — deterministic, reproducible. Context corruption (D2) is reported as a judged candidate, with an explicit caveat that it's a semantic LLM judgment, not a fact. |
| Input | Your running system | The traces those platforms already collect |

---

## Where causal corruption analysis works — a scoped claim, not a hedge

Loop detection (D1) works on any OTel trace with GenAI semantic conventions. No framework assumptions.

Context-corruption analysis (D2) is deliberately scoped to where it has an actual subject. Four conditions, all measured, not assumed:

1. **A downstream consumer kept an uncorrupted reference.** If nobody did, the corruption is self-consistent — the code and the check were both built on the same truncated input, so nothing disagrees, and there is no failure to observe.
2. **The loss is lexical/structural, not purely semantic.** A deterministic check needs something with a canonical form to look for (an identifier, a code, a name) — paraphrased-away meaning has no anchor to detect.
3. **The transfer is traceable** — either addressed as its own event (e.g. LangGraph's `Command(goto=..., update=...)`) or reconstructable from the data itself.
4. **The cause among candidates is semantic**, which a deterministic ranking cannot resolve on its own — this is exactly what `--deep`'s judge is for.

This is the blueprint for where D2 has a subject at all, not a list of what's missing. Full derivation and measurements: `PERPETRATOR_SPEC.md` §1.5–§1.8. Supporting a new framework or application convention means writing one function — an *outcome-policy* that recognizes that system's own failure marker (two exist today, one of them backing the demo above).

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

Detectors run deterministically; the optional `--deep` judge sits between detection and reporting, ranking D2's candidates by semantic relevance to the observed failure — never on the default path, never called without `--deep`. Full architecture, corpus measurements, and the reasoning behind every scoping decision above: [`PERPETRATOR_SPEC.md`](PERPETRATOR_SPEC.md).

---

Debt that was measured and consciously left open — unwired APIs, fields with no producer, tests weaker than their names suggest — is written down in [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) rather than left for a reader to discover.

---

## Built the hard way

Three real bugs in shared detector logic were found and fixed while building this, not smoothed over: two encoding-symmetry bugs in the content matcher (`38d6588`, `8dfef5b`) and a blind spot in corruption detection for the case where a handoff's recipient is itself the failure (`92edc1d`). All three were dormant for weeks — the test corpus never happened to exercise that code path — and all three were caught by the project's own golden-snapshot regression discipline before they shipped, not found in production. Full history in `PERPETRATOR_SPEC.md`'s changelog.
