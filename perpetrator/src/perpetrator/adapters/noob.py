from __future__ import annotations

from typing import Literal

from perpetrator.models import Event

_QA_FAILURE_REPORT_MARKER = "DID NOT pass"


def noob_outcome_policy(event: Event) -> Literal["success", "failure"] | None:
    """Project NoOB-specific adapter (spec 4.5 amendment) -- NOT a generic
    mechanism, and not imported by perpetrator.ingest or any detector.

    This marker is NOT read from QA's own LLM-generated JSON verdict (that
    would repeat Extraction's Week 3 fragile-JSON lesson, research/week3/
    extraction-baseline.md's one false negative). It matches
    INTERPRET_SYSTEM_PROMPT, a hardcoded, non-interpolated string constant
    tester.py itself sends (Project NoOB/src/project_noob/agents/tester.py:
    66-82) -- verified at tester.py:315-330 that this exact prompt is sent
    ONLY inside the `else` branch of `if passed: ... else: ...`, a plain
    boolean gate in Python control flow, not a content heuristic. The
    zero-FP/FN result across all 14 Corpus v1 traces (see
    tests/adapters/test_noob_policy_corpus_v1.py) is corroborating evidence,
    not the primary guarantee -- the primary guarantee is this source-level
    gate. The real fragility is prompt-text drift across NoOB code versions
    (traceable via each trace's noob_commit in manifest.json), not
    corpus-sample overfitting -- see the Week 4 plan's Task 3 gate section
    for the full reasoning.

    Returns None (no opinion) for every other event -- this policy only
    recognizes ONE specific failure shape and must never claim "success"
    for anything, since a NoOB run finishing without this call could mean
    genuine success OR a failure this policy doesn't know how to recognize
    (e.g. the hard_error case)."""
    if event.agent != "qa":
        return None
    for m in event.inputs.messages:
        if m.role == "system" and _QA_FAILURE_REPORT_MARKER in m.content:
            return "failure"
    return None
