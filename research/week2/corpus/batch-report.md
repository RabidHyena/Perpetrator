# Corpus v1 batch report

`scripts/run_corpus_batch.sh` (NoOB) itself crashed at the very end of the
run (exit code 2, `syntax error near unexpected token '('` at its own line
145) instead of writing this file — root cause: the running script file was
edited on disk twice (fixing an earlier `classify_outcome` bug) while the
background process was still executing it. Bash reads script files from disk
incrementally rather than loading the whole file into memory up front; the
in-place edits shifted byte offsets, and the process's own read position for
the trailing report-writing code (past the point already read/executed) was
corrupted as a result. `consecutive_capacity_failures` was `0` at the time
(confirmed via the last "Batch: ... finished" line printed before the crash)
— this was **not** a real 3-consecutive-capacity-failure abort. Lesson: never
edit a script file on disk while a background process is still executing it
from that path; wait for it to exit, or write fixes to a new file.

All 10 real pipeline runs completed and captured successfully regardless —
each iteration's own `capture_run.sh` invocation independently copied its
trace and appended to `manifest.json` before the crash occurred. This report
is reconstructed from `run-logs/*.log` and `manifest.json` via
`analyze_batch.py`, with `run_corpus_batch.sh`'s own `classify_outcome` bugs
fixed (see that script's history): outcome is `timeout` if the pipeline's own
`Timeout: pipeline exceeded` line is present, `capacity_failure` only if a
line starting with `Error:` cites ResourceExhausted/rate-limit/429 (a
resolved in-flight 429 that the retry policy absorbed does **not** count),
`success` if `manifest.json`'s `pipeline_exit_code` is 0, else `other_error`.

Model/timeout per `research/week2/corpus-strategy.md`:
`nvidia/llama-3.3-nemotron-super-49b-v1.5`, `pipeline_timeout_seconds=3600`.

| Run | Idea | Outcome | Duration | Trace bytes | Nodes reached | 429 seen | Connection error seen |
|---|---|---|---|---|---|---|---|
| week2-run-1-todo | simple todo list web app | success | 1047s | 797636 | ba, sa, architect, file_generator, test_writer, reflect, qa, output, memory | no | no |
| week2-run-2-bookmarks | REST API for a bookmark manager with tags and search | timeout | 3603s | 2901841 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | no | yes |
| week2-run-3-wordcount | CLI tool that counts word frequency in a text file, with --top-n and --exclude-stopwords flags | timeout | 3602s | 1475481 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | no | yes |
| week2-run-4-tictactoe | real-time multiplayer tic-tac-toe with websockets and a lobby system | other_error (Connection error, network retries exhausted) | 117s | 131690 | ba, sa | no | yes |
| week2-run-5-mdsite | Markdown-to-HTML static site generator with syntax highlighting and a table of contents | timeout | 3603s | 1647533 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | no | yes |
| week2-run-6-urlshort | URL shortener service with click analytics and rate limiting | timeout | 3604s | 1833272 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | yes (absorbed) | yes |
| week2-run-7-kanban | Kanban board REST API with drag-and-drop ordering and WIP limits per column | timeout | 3604s | 1752967 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | no | no |
| week2-run-8-expense | Expense splitter CLI for group trips with multiple currencies and settlement suggestions | timeout | 3603s | 2130492 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | no | no |
| week2-run-9-recipe | Recipe manager with ingredient scaling and unit conversion | success | 2709s | 1773936 | ba, sa, architect, file_generator, test_writer, reflect, qa, output, memory | no | no |
| week2-run-10-jobqueue | Job queue with retry, dead-letter handling, and a simple web dashboard | timeout | 3603s | 3026545 | ba, sa, architect, file_generator, test_writer, reflect, qa, code_fixer | yes (absorbed) | no |

## Coverage summary

- **Reached `qa_node`: 9/10** (all except run-4, which died to a hard
  connection error during `sa_node`/`architect_node` before ever reaching QA).
- **Reached `code_fixer_node`: 7/10** (run-2, 3, 5, 6, 7, 8, 10) — every one
  of these got QA feedback requiring fixes and entered the fix loop. Week 2's
  "at least one code_fixer_node trace" requirement is met 7x over.
- **Clean end-to-end traces (success, reached `output_node`/`memory_node`):
  2/10** (run-1-todo, run-9-recipe). **Neither of these exercised
  `code_fixer_node`** — QA passed clean on both. Corpus limitation: 7 traces
  demonstrate the qa→code_fixer handoff, but none of them is also a complete,
  non-timed-out trace — every code_fixer_node observation in this batch is
  truncated mid-fix-loop by the 3600s ceiling, not a full run that reaches
  `output_node` afterward.
- **`reflect_node` fix-mode handoff to `file_generator_node`**
  (`developer.py`'s `FIX_MODE_PROMPT` branch): directly observed in the raw
  logs (`fix_mode=True` on multiple `Generating file` lines) across the
  timed-out runs — Week 2's other previously-unexercised coverage requirement
  is also met.
- **Transient 429s**: 2/10 runs (run-6, run-10) logged at least one `429 Too
  Many Requests`, both absorbed by the retry policy (6 attempts,
  exponential backoff) without killing the run — contributing to elapsed
  time, not to failure.
- **Connection errors**: 5/10 runs (run-2, 3, 4, 5, 6) logged at least one
  `Connection error`. In 4 of those it was absorbed by the network-retry
  policy (3 attempts) and the run continued; in run-4 it exhausted all 3
  attempts and killed the run at 117s — the only hard failure in the batch
  not attributable to the 3600s ceiling.

## Implication for the model question

7 of 9 runs that got past `sa_node`/`architect_node` alive **eventually
reached `code_fixer_node` but then ran out of the 3600s budget inside the
qa→code_fixer→reflect loop itself**, not before reaching QA. This shifts
where the bottleneck actually is: nemotron reliably gets a run through BA,
SA, Architect, the file-generation fan-out, and QA — the expensive part is
the *iteration* once QA finds issues (each fix call pays nemotron's
reasoning-token overhead again, sequentially, potentially across multiple
QA→fix rounds up to `max_iterations: 5`). Doubling the ceiling
(1800→3600s) was not enough headroom for that loop on 7 of 10 ideas.
