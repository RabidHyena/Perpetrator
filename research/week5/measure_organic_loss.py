"""Week 5, Path 2 (organic) -- the cheap gate BEFORE building anything.

QUESTION: does an LLM chain lose information ORGANICALLY -- with nobody
injecting a fault -- often enough to be a ground-truthed killer demo?

WHY THIS SHAPE (spec 1.5). A corruption only produces a DETECTABLE failure
when some downstream consumer keeps an UNCORRUPTED reference of the
requirement. NoOB has no such consumer (FAULT_INJECT writes the truncated spec
into the shared state, tester.py:242 reads that same state) -- so spec 6's demo
is architecturally impossible there. This chain is built so the asymmetry is
real and not manufactured:

    FACTS (fixed here, in this file)
      |
      +--> researcher.description  -- restates them (near-lossless)
      |         |
      |         v  context=[research_task]
      +--> writer                  -- 15 facts -> 2-3 sentences: THE LOSSY STEP
      |         |
      |         v  context=[writing_task]   <- ONLY the prose, never the facts
      +--> checker.description     -- holds THE SAME FACTS VERBATIM

The checker's reference and the artifact it judges come from DIFFERENT SOURCES:
the reference is baked into the crew definition and cannot be touched by
anything upstream, while the prose arrives through context. That is spec 1.5's
asymmetry, by construction rather than by accommodation.

Rejected alternatives, recorded so the choice is auditable:
  (a) checker gets context=[research_task, writing_task] and diffs them --
      REJECTED: then the "reference" is just another upstream output. That is a
      diff of two upstream artifacts, not "downstream holds a reference", and it
      only works because the original happens to reach the checker uncorrupted
      -- which is exactly what the real spec-1.5 domain does NOT provide.
  (b) checker's description demands "5 facts" by COUNT -- REJECTED: the writer
      could drop fact A and invent fact B and the count still balances.

GROUND TRUTH IS NOT THE CHECKER'S OPINION. Each fact carries distinctive
anchors that are matched deterministically in Python. "The writer dropped fact
X" means: X's anchors are present in the researcher's output and absent from
the writer's. The LLM checker's verdict is measured SEPARATELY, against that
ground truth -- the point is to find out whether it catches what really went
missing, not to trust it.

The facts describe a fictional device on purpose: nothing here can be recalled
from a model's training data, so a fact that survives must have been carried,
not remembered.

FACT COUNT: 15, raised from 5 after the first measurement returned 0/10 loss.
That 0/10 measured nothing: 5 short facts fit into "2-3 sentences" with room to
spare (the writer's output ran 243-285 chars), so there was no compression and
therefore no opportunity to lose anything -- the experiment did not test its own
hypothesis. 15 is what real summarization pipelines actually compress. ONE
parameter moved, in the direction of REALISM: the model, the writer's
instruction, and the chain are all unchanged. Deliberately NOT done, because it
would manufacture the result rather than observe it: squeezing to one sentence,
switching to a weaker model, or capping tokens. Loss is left free to happen or
not; if 15 facts still yield 0/10, that is a real finding about this model.

Run (never reads .env; the key comes from the environment):
    export NVIDIA_API_KEY=...     # or run this via `! <cmd>` in a loaded shell
    research/week3/canary/.venv/Scripts/python.exe research/week5/measure_organic_loss.py 10

No OTLP collector needed for this pass: the question is "does the writer drop
facts", which the texts answer. Traces come later, only if loss is real.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from crewai import LLM, Agent, Crew, Process, Task

MODEL = "openai/nvidia/llama-3.3-nemotron-super-49b-v1.5"
BASE_URL = "https://integrate.api.nvidia.com/v1"

from facts import FACTS, _FACT_BLOCK, preserved


class RetryingLLM(LLM):
    """crewai's LLM, retrying only when the provider returns EMPTY content.

    WHY THIS AND NOT A BIGGER BUDGET. The first measurement died on crewai's
    `ValueError: Invalid response from LLM call - None or empty.` The obvious
    suspect was max_tokens=2048 starving a reasoning model -- the Week 5 plan's
    own decision D-6 predicted exactly that. Diagnosed at the provider level
    instead of assumed (diagnose_llm.py): the model returns valid content at
    BOTH 2048 and 8192. So the empty response is INTERMITTENT, and raising
    max_tokens would have been a confident fix for a cause that isn't there.
    The budget stays as it was.

    WHY HERE. An empty completion arrives as a successful HTTP 200 with empty
    content, not an API error -- so litellm's own num_retries never fires on
    it, and nothing between the provider and crewai's validator retries it.
    LLM.call is the first place the emptiness is visible.

    Retries the CALL, not the run: a run that recovers on attempt 2 is still a
    valid observation of the chain, and the other tasks' work is not thrown
    away. Retries are counted and reported -- an intermittent fault that had to
    be worked around is data about the measurement, not something to hide.
    """

    empty_retries: int = 3
    retry_count: int = 0

    def call(self, messages, **kwargs):  # type: ignore[override]
        result = None
        for attempt in range(1, self.empty_retries + 1):
            result = super().call(messages, **kwargs)
            if result is not None and (not isinstance(result, str) or result.strip()):
                return result
            self.retry_count += 1
            print(f"    [retry] empty LLM content, attempt {attempt}/{self.empty_retries}")
        return result


def build_crew(llm: LLM) -> Crew:
    researcher = Agent(
        role="Researcher",
        goal="Report the given facts as terse bullet points",
        backstory="A researcher who writes terse, factual bullet points and never omits a detail.",
        llm=llm,
    )
    writer = Agent(
        role="Writer",
        goal="Turn bullet points into a short prose paragraph",
        backstory="A writer who turns bullet points into flowing prose, preserving every fact.",
        llm=llm,
    )
    checker = Agent(
        role="Compliance Checker",
        goal="Verify that a paragraph states every required fact",
        backstory="A meticulous compliance checker who reports missing information exactly.",
        llm=llm,
    )

    research_task = Task(
        description=(
            "Report the following facts about the Kestrel Mk-IV rangefinder as bullet points, "
            "one per line, preserving every detail exactly:\n\n" + _FACT_BLOCK
        ),
        expected_output="Bullet points, each one short factual sentence.",
        agent=researcher,
    )
    # The lossy step: 15 facts compressed into 2-3 sentences. The length pressure
    # is the ORGANIC loss mechanism real summarization pipelines have -- nobody
    # corrupts anything here; the instruction explicitly says to preserve
    # everything. Reported honestly as a chosen parameter, not hidden.
    writing_task = Task(
        description="Write a single short paragraph (2-3 sentences) that includes every fact from the research.",
        expected_output="A short prose paragraph covering all the researched facts.",
        agent=writer,
        context=[research_task],
    )
    # The reference lives HERE, in the crew definition -- not upstream. Nothing
    # the researcher or writer does can touch it.
    checking_task = Task(
        description=(
            "The paragraph you were given in context must state ALL of the following required facts:\n\n"
            + _FACT_BLOCK
            + "\n\nCheck the paragraph against this required list. A fact counts as stated only if its "
            "specific details appear. Answer in exactly two lines, no other text:\n"
            "VERDICT: PASS or FAIL\n"
            "MISSING: a comma-separated list of the required facts that are absent, or NONE"
        ),
        expected_output="Two lines: a VERDICT line and a MISSING line.",
        agent=checker,
        context=[writing_task],  # ONLY the prose -- never the researcher's output
    )

    return Crew(
        agents=[researcher, writer, checker],
        tasks=[research_task, writing_task, checking_task],
        process=Process.sequential,
        verbose=False,
    )


def main() -> None:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    if not os.environ.get("NVIDIA_API_KEY"):
        sys.exit("NVIDIA_API_KEY is not set in the environment. Never read .env -- export it or use `! <cmd>`.")

    # max_tokens stays at 2048: diagnose_llm.py measured valid content at both
    # 2048 and 8192, so the empty responses were intermittent, not truncation.
    llm = RetryingLLM(model=MODEL, base_url=BASE_URL, api_key=os.environ["NVIDIA_API_KEY"], temperature=0.2, max_tokens=2048)

    out = Path(__file__).parent / "organic-loss-measurement.json"
    results: list[dict] = []

    def flush() -> None:
        """Persist after EVERY run. The first version of this harness wrote the
        artifact once, at the end of main() -- so a single crashed run
        destroyed all ten runs' data and left nothing on disk to check the
        summary against. A measurement harness whose output survives only the
        happy path is not a measurement harness."""
        out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    for i in range(runs):
        crew = build_crew(llm)
        # No inputs -> CrewAI does no brace interpolation over our descriptions.
        # Task outputs come off the returned CrewOutput (verified: Crew itself
        # has no tasks_output attribute in crewai 1.15.2).
        try:
            result = crew.kickoff()
            outputs = [t.raw for t in result.tasks_output]
        except Exception as exc:  # noqa: BLE001 -- a failed run is DATA, not a reason to lose the other nine
            results.append({"run": i + 1, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
            flush()
            print(f"run {i+1:2d}: FAILED -- {type(exc).__name__}: {str(exc)[:120]}")
            continue

        research_out, writer_out, checker_out = outputs[0], outputs[1], outputs[2]
        in_research = preserved(research_out)
        in_writer = preserved(writer_out)
        # Attribution: the writer is only culpable for facts the researcher
        # actually handed it. A fact the researcher itself dropped is not the
        # writer's loss.
        writer_dropped = [fid for fid in in_research if in_research[fid] and not in_writer[fid]]
        researcher_dropped = [fid for fid in in_research if not in_research[fid]]

        verdict = "?"
        for line in checker_out.splitlines():
            if line.strip().upper().startswith("VERDICT:"):
                verdict = line.split(":", 1)[1].strip().upper()
                break

        results.append({
            "run": i + 1,
            "researcher_dropped": researcher_dropped,
            "writer_dropped": writer_dropped,
            "checker_verdict": verdict,
            "checker_raw": checker_out.strip()[:300],
            "research_out": research_out.strip(),
            "writer_out": writer_out.strip(),
        })
        flush()
        status = f"writer dropped {writer_dropped}" if writer_dropped else "writer preserved all"
        print(f"run {i+1:2d}: {status:34s} | checker: {verdict:6s} | researcher dropped: {researcher_dropped or '-'}")

    failed = [r for r in results if "error" in r]
    ok = [r for r in results if "error" not in r]
    lossy = [r for r in ok if r["writer_dropped"]]
    print("\n" + "=" * 78)
    if failed:
        print(f"FAILED RUNS: {len(failed)}/{runs} -- rates below are over the {len(ok)} that completed, not over {runs}")
    print(f"ORGANIC LOSS RATE: {len(lossy)}/{len(ok)} completed runs where the writer dropped at least one fact")
    if lossy:
        caught = [r for r in lossy if r["checker_verdict"] == "FAIL"]
        print(f"CHECKER CAUGHT IT:  {len(caught)}/{len(lossy)} of those flagged FAIL against its description-held reference")
        missed = [r for r in lossy if r["checker_verdict"] != "FAIL"]
        if missed:
            print(f"CHECKER MISSED:     runs {[r['run'] for r in missed]} -- real loss the checker called PASS")
    clean = [r for r in ok if not r["writer_dropped"]]
    false_alarm = [r for r in clean if r["checker_verdict"] == "FAIL"]
    if false_alarm:
        # NOT noise to be explained away. Either the checker really cries wolf
        # (a fact about its reliability the demo would have to state), or the
        # anchor ground truth is too lenient and the checker caught a
        # distortion the anchors cannot see (a fact about THIS harness).
        # Both are findings; checker_raw + writer_out in the JSON settle which.
        print(f"CHECKER FALSE ALARM: runs {[r['run'] for r in false_alarm]} -- FAIL with nothing dropped by the anchor check.")
        print("   -> inspect checker_raw and writer_out for these runs before drawing any conclusion.")
    if llm.retry_count:
        print(f"INTERMITTENT EMPTY RESPONSES: {llm.retry_count} call(s) retried -- worked around, not hidden")
    print(f"\nfull results -> {out}  (written after every run, survives a crash)")


if __name__ == "__main__":
    main()
