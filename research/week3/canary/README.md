# Week 3 validation canary

`foreign_trace.json` — one real trace from a minimal 2-agent CrewAI script
(`crew_app.py`), instrumented with `opentelemetry-instrumentation-crewai==0.62.1`
(same openllmetry release number as NoOB's own `langchain` instrumentation).
Captured 2026-07-14, model `nvidia/llama-3.3-nemotron-super-49b-v1.5` via
`https://integrate.api.nvidia.com/v1`.

**Schema compatibility with `schema_v1` — OPEN QUESTION, resolved empirically
in Step 5, not assumed from the shared version number:**

Command run (per `perpetrator/`'s own convention — see `task-3-report.md` —
the ambient `python` lacks `orjson`, so `perpetrator/.venv/Scripts/python.exe`
is invoked directly):

```
cd C:\workspace\Perpetrator
perpetrator/.venv/Scripts/python.exe -c "
from pathlib import Path
from perpetrator.ingest import parse_trace_file

result = parse_trace_file(Path('research/week3/canary/foreign_trace.json'))
print('events parsed:', len(result.events))
print('skipped:', result.skipped)
print('warnings:', result.warnings[:5])
print('agents derived:', sorted({e.agent for e in result.events if e.agent is not None}))
print('events with agent=None:', sum(1 for e in result.events if e.agent is None))
"
```

Verbatim output:

```
events parsed: 2
skipped: 0
warnings: []
agents derived: []
events with agent=None: 2
```

**Result: PASS.** `schema_v1.detect()`/`build_event()` recognizes CrewAI's
attribute shape with zero new Ingest code, exactly as the shared-openllmetry-
release hypothesis predicted — no `schema_v2` row is needed. The raw trace
has 7 spans total (`crewai.workflow`, two `*.agent` spans, two `*.task`
spans, two `*.llm` spans — checked directly against the raw OTLP JSON); only
the 2 `*.llm` spans carry `gen_ai.input.messages`/`gen_ai.output.messages`,
so `detect()` correctly matches exactly those 2 and ignores the other 5
structural spans (the same behavior NoOB's own non-LLM spans get — see
`dispatch.py`'s "not matched -> continue" branch). `skipped: 0` and
`warnings: []` confirm both matched spans built cleanly into `Event`s.

As predicted, `agent` derivation returned `None` for both events:
`derive_agent`'s current default (`schema_v1.py`'s `_EXECUTE_TASK_RE`,
matching `execute_task <name>_node`) is a LangGraph-specific span-naming
convention. CrewAI's spans are named things like
`openai/nvidia/llama-3.3-nemotron-super-49b-v1.5.llm`, `Researcher.agent`,
`<task description>.task` — none match the regex, at any of the 6 ancestor
levels walked. This is expected, not a bug: Extraction's
`prune_candidates`/matching logic does not require `agent` to be set (spec
3.5's general fallback is "root span of the subtree"), so it does not block
Task 9's check.

**Known ground truth:** `writing_task` has an explicit `context=[research_task]`
dependency (CrewAI's own handoff mechanism) — this is one real, known handoff
we can check Extraction against in Task 9, independent of whether `agent`
derivation works.

**Two deviations from the brief's literal `pyproject.toml`/`capture_canary.sh`,
both required to get a real trace out of this environment — documented here,
not silently substituted:**

1. **`litellm` pin.** The brief's `pyproject.toml` listed plain `"crewai"`.
   `uv sync` resolves that cleanly, but at runtime `crewai==1.15.2`'s `LLM()`
   constructor raises `ImportError` for any non-"native" model string (our
   `openai/nvidia/llama-3.3-nemotron-super-49b-v1.5` against a custom
   `base_url` is not one of crewai's now-native providers) unless the
   `litellm` fallback package is installed — a newer `crewai` behavior than
   the brief anticipated. Installing it via `crewai[litellm]` alone pulls
   `litellm==1.92.0`, which bundles a Rust extension (`litellm-rust`) with no
   prebuilt Windows wheel; building it from source fails in this environment
   (`link.exe` cannot link the `target-lexicon`/`ring` build scripts — no
   working Rust/MSVC toolchain here). Pinned `"litellm<1.92"` (resolves to
   `1.91.3`, the last pure-Python release satisfying crewai's own
   `litellm<2,>=1.84.0` extra constraint) — installs from a wheel, no
   compilation needed.
2. **`CREWAI_DISABLE_TELEMETRY=true`.** `crewai` has its own internal
   `Telemetry` singleton (`crewai/telemetry/telemetry.py`) that claims the
   global OpenTelemetry `TracerProvider` slot at import time, pointed at
   CrewAI's own SaaS endpoint. Because OTel only allows the global provider
   to be set once, this silently wins the race against `crew_app.py`'s own
   `configure_tracing()` (which then only logs "Overriding of current
   TracerProvider is not allowed" and no-ops) — the crew still runs and
   produces real output, but zero spans ever reach the local collector.
   Verified directly (see git history of this file / task report): with
   `CREWAI_DISABLE_TELEMETRY=true` exported before `uv run python
   crew_app.py`, `trace.get_tracer_provider()` stays an unset
   `ProxyTracerProvider` through `import crewai`, so `crew_app.py`'s own
   provider installs successfully. `capture_canary.sh` now exports this
   before invoking the script. This only disables CrewAI's own anonymous
   SaaS telemetry — unrelated to and does not affect the OTLP-to-localhost
   export this canary depends on.

Neither deviation changes what is being tested: this is still a real,
independent CrewAI trace via the same openllmetry `0.62.1` instrumentation
named in the brief. No fallback framework was substituted.

**Security incident and remediation (see `research/week3/findings.md` for the
full project-level writeup):** the first captured trace leaked a real
NVIDIA API key in plaintext — `opentelemetry-instrumentation-crewai==0.62.1`
unconditionally dumps `str(obj.__dict__)` for LLM/Agent-kind spans
(`crewai_span_attributes.py`'s `_extract_attributes`), and `crewai`'s `LLM`
class is a pydantic `BaseModel` with `api_key` as a declared field
(`crewai/llms/base_llm.py`) — so the resolved key always lands in
`__dict__` and gets serialized, regardless of how it was supplied to the
constructor. **No application-level configuration avoids this**; it is a
defect in the instrumentation library itself. Remediation, in order:
1. The exposed key was rotated by the user immediately.
2. The leaking commit was `git reset` off branch history (never pushed) and
   the orphaned blob was purged from the local object store
   (`git reflog expire --expire=now --expire-unreachable=now --all && git gc
   --prune=now --aggressive`) — confirmed via `git cat-file -e` returning
   "missing" for both the old commit and blob hashes.
3. `capture_canary.sh` (and NoOB's `scripts/capture_run.sh`, same risk on
   any trace) now run two defense-in-depth steps between trace-stabilization
   and copy: (a) in-process redaction of the literal known secret env-var
   value (never passed as a CLI arg, never echoed), then (b) a mandatory
   shape-based gate (`api_key=`/`nvapi-`/`sk-`/`Bearer` patterns) that
   **hard-aborts** (`exit 1`, before the `cp`) if anything secret-shaped
   remains — verified behaviorally (not just read) to actually stop the
   pipeline before any copy, using the literal committed script bytes
   against both a poisoned and a clean synthetic trace file.
4. This `foreign_trace.json` is the recaptured, gate-verified-clean result
   (0 pattern matches on the destination file, independently re-checked
   after copy, not just trusted from the script's own log).

**Rules for this trace (per the controller's explicit instruction):**
- NOT part of Corpus v1. NOT used to tune any Suppression/Extraction threshold.
- Consumed exactly once, in Week 3's final task (canary check), after all
  thresholds are already fixed from the Corpus v1 baseline.
- If Extraction finds nothing on this trace, that is itself the honest
  result to report — not a reason to go back and re-tune against it.
