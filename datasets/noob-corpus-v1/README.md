# NoOB Corpus v1

14 OpenTelemetry traces of a LangGraph multi-agent pipeline building small
web applications, each with a hand-assigned ground-truth failure label.

This is the corpus every measured claim in Perpetrator's `README.md`,
`PERPETRATOR_SPEC.md`, and `KNOWN_LIMITATIONS.md` is measured against, and
the data the detector test suite runs on.

## Provenance

| | |
|---|---|
| Producing pipeline | Project NoOB, a LangGraph agent pipeline (Architect → SA → generators → Tester/QA → code_fixer) |
| Pipeline commit | `9f211262c1afc11f797d3d485dcd7ce74cfbc2e4` |
| Provider | NVIDIA NIM (`https://integrate.api.nvidia.com/v1`) |
| Model | `nvidia/llama-3.3-nemotron-super-49b-v1.5` — all 14 traces |
| Parallel generators | 2 |
| Instrumentation | OpenTelemetry Python SDK 1.43.0, OTLP export |
| Total | 14 traces, 22,812,724 bytes, 41,242 seconds of wall-clock pipeline time |

Every trace was captured by the pipeline's own `capture_run.sh`, one
invocation per run.

## Layout

```
manifest.json          provenance + ground-truth label for all 14 traces
week2-run-*.json       10 unmodified pipeline runs
week2-fix-*.json        4 runs with a controlled change (see mechanism below)
run-logs/*.log         raw stdout of the 10 week2-run-* pipeline invocations
batch-report.md        narrative report of the capture batch, including how
                       the batch script itself crashed and why the runs are
                       unaffected
label_manifest.py      the one-off script that wrote the `label` fields
verify_fault_inject.py verification that the injected cut landed as specified
analyze_batch.py       batch summary helper
```

### Trace file format

JSON Lines, **not** a single JSON document. Each line is one OTLP export
batch: `{"resourceSpans": [...]}`. A whole-file `json.load()` will fail with
`Extra data`; read line by line.

## Label schema

Each entry in `manifest.json`'s `traces` list carries per-run provenance
(`file`, `idea`, `provider`, `model`, `base_url`,
`max_parallel_generators`, `retry_policy`, `noob_commit`,
`duration_seconds`, `pipeline_exit_code`, `trace_file_bytes`) plus a
`label` object:

| Field | Meaning |
|---|---|
| `failure_type` | Coarse taxonomy: `loop`, `hard_error`, or `null` when the run is not a member of the failure taxonomy |
| `class` | The specific ground-truth situation (see distribution below) |
| `mechanism` | `organic` for unmodified runs; for the two injected runs, the exact fault specification |
| `notes` | Prose explaining what actually happened in that run |

### Distribution

`class` (14 traces):

| class | n | failure_type |
|---|---|---|
| `code_fixer_loop_truncated` | 7 | `loop` |
| `startup_timeout_truncated` | 2 | `loop` |
| `stub_qa_pass` | 2 | `null` |
| `hard_error` | 1 | `hard_error` |
| `injected_defect_absorbed_stub_qa` | 1 | `null` |
| `positive_fix_injected` | 1 | `null` |

`failure_type`: `loop` 9, `null` 4, `hard_error` 1.
`mechanism`: `organic` 12, injected 2.
`pipeline_exit_code`: `1` on 10 traces, `0` on 4.

Exit code and label are deliberately not the same axis: `stub_qa_pass` runs
exit `0` while containing a real defect, which is the reason the corpus is
labeled by hand rather than by exit status.

### The two injected traces

`week2-fix-3-todo-inject.json` and `week2-fix-4-wordcount-inject.json` carry
a deterministic prefix-cut of `tech_spec` in `sa.py`'s `sa_node`, applied
before Architect reads `state["tech_spec"]`
(`FAULT_INJECT=truncate_sa:0.4` and `:0.25` respectively). These are the
only traces in the corpus with a known, deliberately placed root cause, and
`week2-fix-4-wordcount-inject.json` is the trace used as the worked example
throughout Perpetrator's documentation.

## What this corpus does NOT represent

Stated explicitly, because the sample is narrow in ways that matter:

- **One model.** All 14 traces come from a single model. Nothing here
  supports a claim about failure modes of any other model.
- **One framework, one pipeline.** LangGraph, and specifically Project
  NoOB's agent topology. Failure classes like `code_fixer_loop_truncated`
  are properties of *this* pipeline's design, not of multi-agent systems
  generally.
- **Synthetic tasks.** Ten small web-app ideas chosen for the capture run,
  not production workloads and not user-reported failures.
- **14 traces.** Small enough that a single trace is 7% of the corpus. Class
  counts of 1 and 2 are anecdotes, not rates. No frequency claim about how
  often multi-agent systems fail this way can be drawn from this file.
- **Two injected faults of one kind.** Both are the same mechanism
  (a prefix-cut before a handoff) at two magnitudes. The corpus contains no
  other injected fault class.
- **Labels are one person's reading.** They were assigned by inspecting each
  run, not by an adjudicated multi-rater process, and there is no inter-rater
  agreement number.

Cost data is absent: the traces carry no priced token accounting, which is
why the cost-attribution detector (D3) is unimplemented rather than merely
untested.

## Which tests read this corpus

```
perpetrator/tests/adapters/test_langgraph_dispatch_index_corpus_v1.py
perpetrator/tests/adapters/test_langgraph_policy_corpus_v1.py
perpetrator/tests/adapters/test_noob_policy_corpus_v1.py
perpetrator/tests/deep/test_offline_by_default.py
perpetrator/tests/detectors/test_context_corruption_corpus_v1.py
perpetrator/tests/detectors/test_golden_snapshot.py
perpetrator/tests/detectors/test_loop_corpus_v1.py
perpetrator/tests/detectors/test_loop_dispatch_filter.py
perpetrator/tests/detectors/test_pipeline_integration.py
perpetrator/tests/ingest/test_corpus_v1_playback.py
```

`test_golden_snapshot.py` is the broadest consumer: it replays every trace
through the full detector stack and asserts the complete decision surface
against a recorded snapshot, so any change in how this corpus is parsed or
scored shows up there first.
