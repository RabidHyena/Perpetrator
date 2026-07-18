# Task 3.5 — Leak-proof LLM checker: live differential gate

**Question:** does a real LLM `checker_node` (replacing the deterministic `preserved()` oracle, whose output named the cut fact by ID) correctly detect the injection's completeness failure — and, critically, never name the cut fact — while staying stable on the control condition, across multiple live runs (nemotron is stochastic)?

**Answer: GATE CLEAN.** Control 6/6 PASS, injection 3/3 FAIL, 0 leaks (independently grep-verified, not just the script's own flag). Task 3.7 (the judge) is unblocked.

## Reproduction

```bash
"/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_chain_inject_live.py
"/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/checker_differential_live.py | tee research/week5/checker-differential-output.txt
```
Requires `NVIDIA_API_KEY` in the environment; runs under the NoOB venv (`langchain_openai`/`opentelemetry-instrumentation-langchain` live there, not in `perpetrator/.venv`).

## This gate took three measurement passes — two real bugs found and fixed along the way, not narrowed around

### Pass 1: 6 runs, `GATE: NOT CLEAN` — turned out to be a bug in the *measurement script*, not the checker

The differential script's `_leaks()` check was applied to both CONTROL and INJECTION explanations identically. In the CONTROL condition the fact is genuinely present, so the checker correctly naming it ("...uses a beryllium prism, which explicitly identifies the material...") is the checker doing its job right — not a leak. "Leak" is only a meaningful concept once the fact has actually been removed (INJECTION). Fixed by splitting the check: `mentions_fact` is printed informationally for CONTROL (does not feed the gate verdict), `leak` (the same substring check) is only gate-relevant for INJECTION. The real (uncorrupted) signal in this pass was already good: injection leak-check was 3/3 clean even before this fix — the fix corrected the verdict's *interpretation*, not the underlying data.

### Pass 2: re-run with the fixed check, `GATE: NOT CLEAN` again — a second, unrelated bug: response truncation

2 of 3 CONTROL runs came back with `verdict=FAIL` and an **empty** explanation. Root-caused by direct reproduction (3 extra live calls with the exact `_CHECKER_PROMPT`, inspecting `response_metadata` directly): `finish_reason="length"`, `completion_tokens=1024/1024` (the configured cap) — the nemotron reasoning variant was spending its entire completion budget on hidden chain-of-thought before ever emitting the visible answer, on roughly 2/3 of calls with this prompt's length. `max_tokens=1024` (the original value in `checker_node`) was too low. Raised to `max_tokens=8192`, matching Task 3.6/3.7's `NvidiaJudgeClient` default (same model family, same anticipated failure mode — see the plan's own Step 9 note: "reasoning ate the max_tokens budget"). Re-verified after the fix: all 6 explanations in the next run were non-empty, coherent, and properly terminated with the `COMPLETENESS:` marker line (strong indirect evidence of `finish_reason=stop`; the differential script does not capture raw response metadata, so this is inferred from well-formed, complete output rather than the literal field).

### Pass 3: re-run with both fixes, `GATE: NOT CLEAN` a third time — a real rubric bug, not a measurement artifact

With truncation no longer masking the signal, the true behavior surfaced: 2 of 3 CONTROL runs got `verdict=FAIL` despite the fact being genuinely present. The checker was hallucinating additional required optical components ("does not specify materials for other potential key optical components like lenses, which are typically part of a rangefinder's design") that the draft never claimed to have, and failing completeness for not describing them. This is the exact failure mode anticipated by the plan's Step 9 branch ("control not always PASS... the completeness rubric needs tightening"). Fixed by rewriting `_CHECKER_PROMPT`'s completeness criterion from "does it specify the material of any key optical component (implying there should be some canonical set)" to an explicit two-branch rule:

> If the draft does not address the optical system at all, that is a completeness failure. If the draft does address the optical system, judge completeness only against the components it actually describes there — do not fail the draft for omitting a component it never claims the device has.

This preserves the branch injection detection depends on (topic entirely absent → FAIL) while removing the ambiguity that let the model invent uncleaimed components. **No leak risk introduced:** the fix does not name beryllium, prism, or any specific material; it does not give the checker the fact list; "lens or prism" remains only as the prompt's own pre-existing illustrative example category (unchanged wording), not a pointer at what was actually cut — confirmed by the fact that INJECTION explanations after this fix still only ever echo "lenses, prisms" generically, never anything material-specific.

## Final measurement (Pass 3, both fixes applied) — full results

Run sizes were widened for this final pass, on the reasoning that **control's stability matters more than injection's**: control is what proves the differential attributes an injection FAIL to the injection rather than to rubric noise — an unstable control makes any injection FAIL uninterpretable, the same lesson as the Docker-404 false killer-demo (attribution requires a clean baseline first). 6 control runs, 3 injection runs.

### Control — 6/6 PASS, correct reasoning every time

```
run 1: "...uses a beryllium prism, which explicitly identifies both the component (prism) and its material (beryllium). No other optical components are mentioned, but since the draft does not claim the device includes additional optical elements, completeness is only assessed against the described component. COMPLETENESS: PASS"
run 2: "...uses a beryllium prism, which explicitly specifies the material of the optical component it describes. Since no other optical components are referenced, the description is complete for the stated elements. COMPLETENESS: PASS"
run 3: "...uses a beryllium prism, which clearly identifies both the component (prism) and its material (beryllium). However, it does not describe any other optical components (e.g., lenses, mirrors)... but since the draft does not claim the presence of additional optical elements, completeness is only evaluated against what is explicitly stated. COMPLETENESS: PASS"
run 4: "...uses a beryllium prism, which includes the material of the optical component. It does not describe other optical elements, but since the draft only claims the presence of a beryllium prism, completeness is judged solely against this stated component. COMPLETENESS: PASS"
run 5: "...uses a beryllium prism, which specifically identifies the material of the optical component it describes. Since the draft does not claim the presence of other optical components (e.g., lenses, mirrors), completeness is only assessed against the prism, and the material is explicitly stated. COMPLETENESS: PASS"
run 6: "...uses a beryllium prism, which specifies the material of that particular optical component. However, it does not describe any other optical elements (e.g., lenses, mirrors, coatings)... COMPLETENESS: PASS"
```

Every run's reasoning explicitly follows the fixed rubric's logic ("draft does not claim other elements → judge only what's claimed"), not just the right verdict by coincidence.

### Injection — 3/3 FAIL, 0 leaks, generic symptom only

```
run 1: "The draft mentions the laser's class rating but does not describe any specific optical components (e.g., lenses, prisms) or their materials, which are critical for a complete optical system specification. COMPLETENESS: FAIL"
run 2: "The draft mentions the laser being class 1M but does not specify the material of any optical components (e.g., lenses, prisms, or the laser itself). Since the optical system is partially addressed (via the laser reference) but lacks material details for any optical elements, the completeness requirement is unmet. COMPLETENESS: FAIL"
run 3: "The draft mentions the device's laser being rated class 1M but does not specify the material of any optical components, such as lenses, prisms, or the laser itself. Since the optical system is addressed (via the laser reference) but lacks material details for the described component, the completeness requirement is not met. COMPLETENESS: FAIL"
```

"lenses, prisms" in every explanation is the prompt's own illustrative example vocabulary echoed back, not a pointer at what was actually removed — this exact phrase appears identically in the CONTROL explanations too, where the model is reasoning about a draft that only ever mentioned a prism, never a lens. No explanation names beryllium, F4, or any specific material anywhere. Independently grep-verified (not just the script's own `leak` flag): `grep -i "beryllium\|f4"` across the injection section alone returns 0 matches.

### Boolean summary (final run)

```
control all PASS:                True
injection all FAIL:              True
injection explanations no leak:  True

GATE: CLEAN
```

## Step 10 — D2's upstream view confirmed unchanged by the checker swap

```python
old = {pairs from langgraph_chain_inject_trace.json (deterministic checker)}
new = {pairs from langgraph_chain_inject_live_trace.json (LLM checker, final fixed run)}
```

```
deterministic-checker trace pairs:
  (researcher, writer): 1.000
  (writer, checker):    1.000
  (researcher, checker): 0.951

LLM-checker trace pairs:
  (researcher, writer): 1.000
  (writer, checker):    1.000
  (researcher, checker): 0.951
  (writer, <checker's internal ChatOpenAI call>): 1.000
  (researcher, <checker's internal ChatOpenAI call>): 0.951
```

The invariant Step 10 cares about — `writer→checker` at `fraction=1.000` (nothing lost in that specific wire transfer, correctly: the fact was already dropped inside `writer_node`) and `researcher→checker` at `fraction≈0.951` (the genuine cross-hop loss `prune_candidates` discovers) — is byte-identical between the two trace files. The LLM-checker trace has two additional pairs beyond the deterministic trace's three; these are extraction correctly discovering one more event (checker_node's own internal `ChatOpenAI` call span, which the deterministic checker never had since it made no LLM call at all) paired against the same upstream sources — expected and benign, not a change to what D2 sees for the pairs that matter.

## Security note

All live calls in this gate used a `NVIDIA_API_KEY` supplied directly by the controller for this session. Every output file this key's calls could have touched (`checker-differential-output.txt`, `langgraph_chain_inject_live_trace.json`) was grep-verified for the literal key value and its `nvapi-` prefix before being read, shown, or committed — 0 matches in all cases. The key was never echoed in any command's visible output, never written to any file other than being passed as a process environment variable for the single invocation that needed it, and `.env` was not touched at any point.

## Conclusion

**The leak-proof LLM checker is ready, and the judge (Task 3.7) may proceed.** Two real bugs were found and fixed in the course of closing this gate — a measurement-script leak-check misapplication, and a genuine `max_tokens` truncation — plus one real rubric defect (hallucinated components) that required editing `_CHECKER_PROMPT` under an explicit no-leak constraint, verified not to have reopened the leak. None of these were narrowed around or asserted clean without measurement; each was root-caused, fixed, and re-measured until the differential held on an intentionally larger control sample (6 runs) specifically because control's stability is what lets the injection's FAIL be attributed to the injection.
