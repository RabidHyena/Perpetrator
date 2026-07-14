# Week 3 findings — process, not Suppression/Extraction

This file tracks project-process findings that don't belong in a single
task's own docs. First entry: a secret-handling incident and the resulting
standing process rule for the rest of the project.

## Incident: third secret leak in the project (2026-07-14)

During Task 1 (non-NoOB validation canary), a real NVIDIA API key was
committed to git in plaintext, inside `research/week3/canary/foreign_trace.json`
(two occurrences, `crewai.agent.agent_executor`/`crewai.agent.llm` span
attributes). Caught by task review before the branch was pushed anywhere.

**Root cause, verified against the installed package source (not assumed):**
`opentelemetry-instrumentation-crewai==0.62.1`'s `_extract_attributes()`
(`crewai_span_attributes.py`) does `for key, value in obj.__dict__.items():
attributes[key] = str(value)` — an unconditional blanket dump of every
instance attribute, no allowlist/denylist. `crewai`'s `LLM` class
(`crewai/llm.py`) subclasses `BaseLLM`, a pydantic `BaseModel` declaring
`api_key: str | None = None` as a first-class field (`crewai/llms/base_llm.py`).
Because it's a pydantic field, the resolved key value always lands in the
instance's `__dict__` once set, regardless of whether it arrived via an
explicit `LLM(api_key=...)` kwarg or an internal env-var fallback inside
crewai/litellm's own resolution logic. **No application-level configuration
change can prevent this leak** — it is a defect in the instrumentation
library itself, not a misconfiguration on our side.

**Remediation:** key rotated by the user immediately; leaking commit
`git reset` off branch history (unpushed) and the orphaned blob purged from
the local object store (`git reflog expire --expire=now
--expire-unreachable=now --all && git gc --prune=now --aggressive`,
confirmed via `git cat-file -e` returning "missing"); trace recaptured
through a fixed pipeline (see below) and independently re-verified clean.
Full detail in `research/week3/canary/README.md`.

## This is the third secret-exposure incident in this project

1. An early session used `sed -i` to edit `Project NoOB/.env` directly —
   caught immediately, disclosed without quoting the key. Led to the
   standing rule: `.env` is fully read-only/invisible, never touched by any
   tool (see `feedback_secret_handling` memory).
2. A second `.env`-adjacent incident (diff-based exposure) reinforced the
   same rule.
3. This incident: a real key leaked not through anything reading `.env`
   directly, but through a third-party OTel instrumentation library
   serializing an in-memory object graph into a trace artifact that then
   got committed.

**All three share a pattern:** every incident came from a mechanism that
*itself* prints/serializes data — a diff, a `str()`/`repr()` dump — not from
this assistant directly reading a secret file. "Never read the secret" is
necessary but was never sufficient on its own: incident 3 proves a
completely disciplined, letter-of-the-rule-compliant capture process (never
opened `.env`, only used the sanctioned `source .env` pattern) can still
produce a leaked artifact, because the leak happened downstream, inside
code we don't control.

## Standing process rule (for the rest of the project, not just Week 3)

**A barrier at the output boundary is mandatory, not optional, for any
script that produces an artifact from a real run and then copies or commits
it.** Concretely: before any `cp`/`git add` of a captured trace or similar
artifact, run a secret-shape gate (`api_key=`, `nvapi-`, `sk-`, `Bearer `,
and similar credential patterns) against the artifact. On a match, **abort**
— `exit 1` before the copy — never warn-and-continue. This is now
implemented in both `research/week3/canary/capture_canary.sh` and
`Project NoOB/scripts/capture_run.sh` (same risk applies to any captured
trace, from any framework), paired with an in-process redaction pass for
any secret value known to be in scope for the run (never passed as a CLI
arg, never echoed) as defense-in-depth ahead of the gate.

Any future script in this project that captures, exports, or otherwise
produces an artifact from a live run touching credentials must include the
same two-layer check (known-value redaction + shape-based hard-abort gate)
before that artifact is copied or committed anywhere.
