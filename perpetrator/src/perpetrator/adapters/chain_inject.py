from __future__ import annotations

import json
from typing import Literal

from perpetrator.models import Event


def chain_inject_outcome_policy(event: Event) -> Literal["success", "failure"] | None:
    """Substrate-specific adapter for research/week5/langgraph_chain_inject_live.py
    (spec 3.6's addressed-injection judge substrate) -- NOT a generic
    mechanism, mirrors perpetrator.adapters.noob.noob_outcome_policy's
    pattern exactly: gate on a fixed, code-emitted marker string, never on
    interpreted LLM content.

    checker_node's own Python wrapper parses the LLM's free-text completeness
    review into a fixed "PASS"/"FAIL" string BEFORE returning -- this policy
    reads that deterministic marker (event.outputs' "verdict" field), never
    the LLM's natural-language explanation. The explanation is read
    separately by the --deep judge's failure_description (Task 3.7); this
    policy's only job is the binary success/failure signal D2 needs to find
    a downstream failure at all.

    Returns None for every other event or shape it doesn't recognize -- this
    policy only knows ONE substrate's ONE marker convention."""
    if event.agent != "checker":
        return None
    json_message = next((m for m in event.outputs.messages if m.is_json), None)
    if json_message is None:
        return None
    try:
        decoded = json.loads(json_message.content)
    except json.JSONDecodeError:
        return None
    verdict = decoded.get("verdict")
    if verdict == "PASS":
        return "success"
    if verdict == "FAIL":
        return "failure"
    return None
