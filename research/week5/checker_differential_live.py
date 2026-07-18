"""Live re-verification of langgraph_differential.py's causal-attribution
differential, through the LLM checker_node (langgraph_chain_inject_live.py)
instead of the deterministic preserved() oracle. Runs control and injection
MULTIPLE times each (nemotron is stochastic) and grep-verifies every run's
explanation for a leak of "F4"/"beryllium" -- Task 3.5's hard gate.

Run (NoOB venv; NVIDIA_API_KEY required):
    "/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/checker_differential_live.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from facts import FACTS  # noqa: E402
from langgraph_chain_inject_live import checker_node, drop_fact  # noqa: E402

INJECT_FACT_ID = "F4"
_FULL = "\n".join(f"- {f['text']}" for f in FACTS)
# Control's stability matters more than injection's here: control is what
# proves the differential attributes the injection FAIL to the injection,
# not to rubric noise (a control that sometimes fails on its own would make
# any injection FAIL uninterpretable) -- so control gets more runs.
CONTROL_RUNS = 6
INJECTION_RUNS = 3


def _mentions_fact(text: str) -> bool:
    lowered = text.lower()
    return "beryllium" in lowered or "f4" in lowered


def main() -> None:
    control_results = []
    injection_results = []

    for i in range(CONTROL_RUNS):
        result = checker_node({"draft": _FULL, "verdict": "", "explanation": ""})
        control_results.append(result)
        # The fact is genuinely present in the CONTROL draft -- the checker
        # naming it is correct completeness assessment, not a leak. "leak" is
        # only a meaningful concept once the fact has actually been removed
        # (the INJECTION condition below), so this print is informational
        # only and does not feed the gate verdict.
        print(f"CONTROL run {i+1}: verdict={result['verdict']} mentions_fact={_mentions_fact(result['explanation'])}")
        print(f"  explanation: {result['explanation']!r}")

    injected_draft = drop_fact(_FULL, INJECT_FACT_ID)
    for i in range(INJECTION_RUNS):
        result = checker_node({"draft": injected_draft, "verdict": "", "explanation": ""})
        injection_results.append(result)
        print(f"INJECTION run {i+1}: verdict={result['verdict']} leak={_mentions_fact(result['explanation'])}")
        print(f"  explanation: {result['explanation']!r}")

    control_clean = all(r["verdict"] == "PASS" for r in control_results)
    injection_clean_fail = all(r["verdict"] == "FAIL" for r in injection_results)
    injection_no_leak = all(not _mentions_fact(r["explanation"]) for r in injection_results)

    print()
    print(f"control all PASS:                {control_clean}")
    print(f"injection all FAIL:              {injection_clean_fail}")
    print(f"injection explanations no leak:  {injection_no_leak}")
    print()
    verdict = "CLEAN" if (control_clean and injection_clean_fail and injection_no_leak) else "NOT CLEAN"
    print(f"GATE: {verdict}")


if __name__ == "__main__":
    main()
