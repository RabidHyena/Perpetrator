# Corpus v1 generation strategy

## Problem

Week 1: 2/3 real runs hit the 1800s `pipeline_timeout_seconds` ceiling on
`nvidia/llama-3.3-nemotron-super-49b-v1.5`, before reaching `qa_node`/
`code_fixer_node`/`output_node`/`memory_node`. Unacceptable for a 10+ trace
corpus that specifically needs `code_fixer_node` and `qa_node` coverage.

## Pilot results

| Model | Idea | Duration | Reached output_node? | Failure |
|---|---|---|---|---|
| nemotron (Week 1 baseline) | todo-list | 1095s | yes | — |
| nemotron (Week 1 baseline) | bookmarks API | 1802s | no | `pipeline_timeout_seconds` (1800s) during `test_writer_node` |
| nemotron (Week 1 baseline) | word-count CLI | 1803s | no | `pipeline_timeout_seconds` (1800s) during `test_writer_node` |
| `meta/llama-3.3-70b-instruct` — single raw call check | — | 200 OK | — | passed the pre-pilot check |
| `meta/llama-3.3-70b-instruct` — full pilot | todo-list | 878s | no | `ResourceExhausted: Worker local total request limit reached (16/16)` during `Developer` (README.md generation) |

**`meta/llama-3.3-70b-instruct` was rejected** despite passing its single-call
pre-check (Task 4 Step 2) — a real single call succeeding is not predictive
of sustained pipeline viability. This model has now failed under real
pipeline load twice on this NVIDIA account (once in Week 1 diagnostics via a
different failure mode — `HTTP 000` timeout — and once here via
`ResourceExhausted`), on two different keys. This reads as a genuine shared-
capacity limitation of this model's worker pool on the free tier, not a
per-key or per-request-shape problem we can engineer around.

A second non-reasoning candidate (per the plan's Step 1 requirement to have
one ready) was **not** piloted — the controller/human made the call to stop
after this second real failure and decide directly rather than spend a third
pilot's worth of real time on an increasingly weak hypothesis (every non-
reasoning model tried under real sustained pipeline load has failed; only
the reasoning model has ever completed a full run on this account).

## Decision

**Keep `nvidia/llama-3.3-nemotron-super-49b-v1.5`. Raise
`pipeline_timeout_seconds` from 1800 to 3600** (`config.yaml`, committed in
NoOB). Reasoning: nemotron is the *only* model that has ever completed a
full NoOB pipeline run end-to-end on this account (Week 1's `run-1-todo`,
1095s, zero errors) — slow and reasoning-token-expensive, but reliable. The
two Week 1 timeouts happened specifically because 1800s wasn't enough
runway for more complex ideas under nemotron's reasoning overhead, not
because the model failed outright. Doubling the ceiling gives those same
ideas roughly 2x the room nemotron actually seems to need, based on how far
into `test_writer_node` both timed-out runs had already progressed before
being cut off.

This is **not** presented as solving the root cause (reasoning-token
overhead is still real and still the reason nemotron is slow) — it is
accepting the tradeoff the pilot evidence actually supports: reliability
over speed, for this account, right now.

## Corpus generation time estimate

Based on real measured nemotron durations only (1095s clean-pass baseline,
two 1800s+ timeouts that had not yet finished):

- Simple ideas (comparable to `run-1-todo`): ~18-20 min each.
- Moderate/complex ideas (comparable to `run-2`/`run-3`, now with 3600s
  headroom instead of 1800s): unknown actual completion time — Week 1 never
  observed one finish. Budget 30-50 min each as a working estimate, not a
  measurement.
- Deliberately-harder ideas aimed at `code_fixer_node` (this plan's Task 5
  requirement): likely the slowest category — an extra `reflect`→fix
  round-trip and possibly multiple QA/fix iterations on top of an
  already-slow model. Budget 45-60 min each as a working estimate.

For 10+ traces (per Task 5's coverage requirements: 3 continuity ideas + 1
deliberately-hard idea + 6+ additional ideas of mixed complexity), a rough
total is **5-8 hours of sequential wall-clock time**, run one at a time via
`capture_run.sh` (parallel runs would corrupt the shared collector trace
file, per Week 1's established constraint). This is a projection built from
one real data point and two incomplete ones — treat it as a planning input
for the STOP GATE conversation, not a commitment.
