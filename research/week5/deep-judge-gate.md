# Task 3.7 — Live `--deep` judge gate on the addressed-injection substrate

**Question:** given D2's deterministic candidate set on the addressed-injection LangGraph chain (`research/week5/langgraph_chain_inject_live_trace.json`) and the leak-proof LLM checker's own free-text failure description (never the deterministic oracle's `missing=['F4']` answer), does a real LLM judge pick the genuine cause **by meaning** — connecting what was lost to what actually failed — with no leaked hint anywhere in its input?

**Answer: the idea works.** A single live call to a weak model (`nvidia/llama-3.3-nemotron-super-49b-v1.5`) produced a decisive, causally sound verdict on the one candidate D2 found. Per the plan's asymmetry rule, this is a positive result on the weak model, not an inconclusive one requiring frontier re-verification.

## D2's candidate list

D2 (`ContextCorruptionDetector`, after the self-failure fix — see "Chain of fixes" below) produced exactly one corruption candidate on this trace, deterministic and unranked:

```
D2 produced 1 corruption candidate (deterministic, unranked):
  eqJFQeSBVN0=->A7q1eZKnnSo=     researcher -> checker    confidence=0.823
```

This is the **only** candidate D2 found on this trace — there is nothing else to rank against it, and none were filtered out. The value of this gate is therefore not in the judge discriminating among several plausible causes (there weren't any), it's in whether the judge's reasoning draws a genuine causal connection between the lost content and the failure symptom on a single candidate, with no leaked hint available anywhere in its input.

## The failure description (checker's own free-text explanation)

Produced by the leak-proof LLM `checker_node` from Task 3.5, verbatim:

```
"The draft mentions the Kestrel Mk-IV's laser is rated class 1M but does not specify the material composition of this optical component or any other optical elements (e.g., lenses, prisms). Since the optical system is partially described (via the laser reference) but lacks material details for the components it does mention, the completeness requirement is unmet.  \n\nCOMPLETENESS: FAIL"
```

Confirmed 0 occurrences of "beryllium" or "F4" in this text. This is not a fresh claim for this gate — it rests on `research/week5/checker-differential-live.md` (Task 3.5's gate), which grep-verified 0 leaks across 3 live injection runs of the same checker prompt and mechanism, and documented why the generic "lenses, prisms" vocabulary in these explanations is the prompt's own illustrative example wording, not a pointer at what was actually cut (it appears identically in CONTROL explanations, where nothing was cut). This gate's failure description is one more instance of that same leak-proof checker, confirmed clean the same way.

## The exact prompt sent

Built by `perpetrator.deep.prompt.build_judge_prompt` (`perpetrator/src/perpetrator/deep/prompt.py`) — reconstructed offline, byte-for-byte, by re-running the same production pipeline (`parse_trace_file` → `chain_inject_outcome_policy` → `langgraph_transfer_policy` → `build_graph` → `extract_handoffs(..., text_similarity_threshold=0.15)` → `merge_hypotheses(LoopDetector + ContextCorruptionDetector)`) against the committed trace file and feeding the recorded `failure_description` back through `build_judge_prompt`, no invented text:

```
You are analyzing a failure in a multi-agent LLM pipeline.

One agent's output was passed to another agent, but part of the content did not
survive the handoff. Several such lossy handoffs happened. Most of them are
harmless: agents legitimately pass different subsets of context to different
recipients. At most one of them explains the downstream failure.

Your job: decide which lost content, IF ANY, semantically explains the failure.
Compare the MEANING of what was lost against what the downstream step actually
failed on. Do not reason about how much was lost, or how far apart the steps
are -- only about whether the missing meaning is what the failure is about.

THE DOWNSTREAM FAILURE:
The draft mentions the Kestrel Mk-IV's laser is rated class 1M but does not specify the material composition of this optical component or any other optical elements (e.g., lenses, prisms). Since the optical system is partially described (via the laser reference) but lacks material details for the components it does mention, the completeness requirement is unmet.  

COMPLETENESS: FAIL

THE CANDIDATES (content that was lost in each handoff):
--- candidate_id: eqJFQeSBVN0=->A7q1eZKnnSo=
lost content:
IV's optical path uses a beryllium prism


Answer with a single JSON object and nothing else:
{
  "ranked": [
    {"candidate_id": "<id>", "rank": 1, "semantic_relevance": 0.0-1.0, "reasoning": "<one sentence>"}
  ],
  "decisive": true|false,
  "abstention_reason": "<why you cannot isolate one, or null>"
}

Rank every candidate. Set "decisive": true ONLY if exactly one candidate
genuinely explains the failure and the others plainly do not. If several are
equally plausible, or none clearly explains it, set "decisive": false and say
why in "abstention_reason". Declining to name a culprit is a legitimate,
useful answer -- an invented one is not.
```

Note that the lost content itself ("IV's optical path uses a beryllium prism") names the cut fact plainly — that is D2's evidence, not a leak of the judge's task. The leak-proofing property under test is entirely about `THE DOWNSTREAM FAILURE` text above it, which is the checker's independent, free-text description and never echoes this material.

## Model and parameters

- Model: `nvidia/llama-3.3-nemotron-super-49b-v1.5` (`NvidiaJudgeClient`, `perpetrator/src/perpetrator/deep/nvidia.py`, `DEFAULT_MODEL`)
- `max_tokens=8192` (raised from the original 1024 after Task 3.5's gate found the same model family's reasoning variant spending its whole completion budget on hidden chain-of-thought — see `checker-differential-live.md` Pass 2)
- `temperature=0.0`

## The verbatim verdict

From `research/week5/fixtures/chain_inject_verdict.json`, `raw_response` field, parsed:

```json
{
  "ranked": [
    {
      "candidate_id": "eqJFQeSBVN0=->A7q1eZKnnSo=",
      "rank": 1,
      "semantic_relevance": 1.0,
      "reasoning": "The lost content explicitly states the material composition (beryllium) of a prism in the optical path, directly addressing the missing information that caused the completeness failure."
    }
  ],
  "decisive": true,
  "abstention_reason": null
}
```

## Reasoning-quality assessment (the actual finding, recorded verbatim)

The reasoning is causal, not superficial. It (1) correctly identifies what the lost content semantically IS (the material composition of an optical component), not the literal string "beryllium"; (2) correctly identifies what the downstream complaint IS (missing material details for optical components, stated generically — the failure description never named beryllium or any specific material); (3) explicitly connects the two causally ("directly addressing the missing information that caused the completeness failure") — the bridge between loss and failure was built by the model from meaning, not supplied by any leaked hint anywhere in its input (confirmed clean by Task 3.5's gate). A superficial/stamped verdict would have read something like "beryllium was lost, a failure exists, selecting rank 1" — this reasoning is not that.

## Classification per the asymmetry rule

**The idea WORKS.** nemotron — the weak model used throughout this project — produced causally sound reasoning connecting the lost content to the failure, decisively, with no leak. Per the asymmetry rule's own text: "weak model succeeds → the idea works, frontier only gets cleaner." This is **not** an inconclusive result requiring frontier re-verification — it is recorded as a positive result, not hedged.

**The "only one candidate" caveat, and why it doesn't weaken the result:** the task the judge was given was "explain the cause," not "discriminate among several plausible causes" — there was nothing to discriminate. The explanation produced is causally correct and verifiable by a human reading the reasoning text above. `decisive=true` here rests on a substantive causal explanation, not an empty ranking of a singleton set.

## Chain of fixes that had to happen before this gate could run cleanly

Three real bugs in shared, widely-used detector logic were found and fixed along the way, not narrowed around:

- `match_structured`'s escape-mismatch (`38d6588`) — symmetric A/B decode fix; the matcher was reporting genuinely-transferred content as lost.
- `match_text`'s escape-mismatch (`8dfef5b`) — the same bug class, second instance, in decode-symmetric block-tiling.
- D2's self-failure detection gap (`92edc1d`) — `_find_downstream_failure` only searched strict descendants, so it was blind to a handoff whose recipient is itself the failing event (exactly this substrate's shape: the checker receives corrupted context and fails on it directly, zero hops). This is the fix that took D2 from **0** candidates to the **1** candidate this gate is built on (see `research/week5/downstream-failure-self-case-fix.md`).

## Re-recording against a different model

The fixture (`research/week5/fixtures/chain_inject_verdict.json`) holds nemotron's specific answer for this specific candidate set. `JudgeClient` is a `Protocol` (`perpetrator/src/perpetrator/deep/judge.py`) — re-recording this gate against a frontier model later requires writing a new client and re-running `research/week5/probe_judge_live_chain_inject.py`, not touching any judge code.
