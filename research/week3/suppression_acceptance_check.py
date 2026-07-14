"""Suppression acceptance check (controller-mandated gate) -- run
find_background on a REAL Corpus v1 trace and confirm with real numbers
that NoOB's actual shared SYSTEM-role boilerplate lands in background while
broadcast HUMAN-role handoff content (e.g. tech_spec/arch_plan, sent
identically to every fan-out sibling) does NOT. Unit tests on synthetic
data are not sufficient sign-off for this subsystem; this script is.

NOTE (post-9b54628 fix): the original version of this script asserted that
SA's tech_spec chunk (from sa_event.outputs.flat_text()) was classified as
background. That assertion encoded the bug this fix corrects: tech_spec is
confirmed (architect.py:346-350, developer.py:315-317) to be embedded in
HumanMessage content downstream in both architect's and file_generator's
prompts -- it is broadcast handoff content, not boilerplate, and under the
role-scoped design it correctly does NOT classify as background. Keeping
that assertion would assert the bug back into existence, so it has been
replaced with the two checks below.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "perpetrator" / "src"))

from perpetrator.ingest import parse_trace_file
from perpetrator.suppression import find_background

TRACE = Path(__file__).parent.parent / "week2" / "corpus" / "week2-run-1-todo.json"


def main() -> None:
    result = parse_trace_file(TRACE)
    events = result.events
    index = find_background(events, shingle_size=20, min_event_count=3)

    file_gen_events = [e for e in events if e.agent == "file_generator"]
    assert file_gen_events, "no file_generator events found in this trace"
    fg_event = file_gen_events[0]
    assert len(fg_event.inputs.messages) >= 2, "expected file_generator inputs to be [system, user, ...]"

    sys_msg = fg_event.inputs.messages[0]
    user_msg = fg_event.inputs.messages[1]
    assert sys_msg.role == "system", f"expected messages[0].role == 'system', got {sys_msg.role!r}"
    assert user_msg.role == "user", f"expected messages[1].role == 'user', got {user_msg.role!r}"

    # 1. Genuine system-role boilerplate positive case: _BASE_RULES
    #    (developer.py:48-68, always the first thing every file_generator
    #    system prompt starts with, per developer.py:226) recurs verbatim
    #    across every file_generator event in this trace -- must be
    #    classified as background.
    base_rules_chunk = sys_msg.content[:40]
    print(f"system-message chunk (_BASE_RULES prefix, 40 chars): {base_rules_chunk!r}")
    for e in file_gen_events:
        assert base_rules_chunk in e.inputs.messages[0].content, (
            "base_rules_chunk unexpectedly missing from a sibling file_generator system message"
        )
    sys_shingle = base_rules_chunk[:20]
    sys_is_background = index.is_background_block(sys_shingle)
    print(f"classified as background: {sys_is_background}")
    assert sys_is_background, "ACCEPTANCE FAILED: real _BASE_RULES chunk (system role) was not classified as background"

    # 2. The actual regression case this fix exists for: a chunk from the
    #    architecture-plan/tech-spec section of the real USER message (NOT
    #    the per-file "Path:"/"Description:" lines at the very end) --
    #    broadcast handoff content, identical across every sibling
    #    file_generator call in this fan-out. Must NOT be classified as
    #    background, and must survive strip_background.
    broadcast_chunk = "In-memory task array synchronized with localStorage on changes"
    print(f"user-message broadcast chunk (from arch plan 'Key Design Decisions'): {broadcast_chunk!r}")
    for e in file_gen_events:
        assert broadcast_chunk in e.inputs.messages[1].content, (
            "broadcast_chunk unexpectedly missing from a sibling file_generator user message "
            "-- this trace may not actually broadcast arch_plan identically; re-verify before trusting this check"
        )
    user_shingle = broadcast_chunk[:20]
    user_is_background = index.is_background_block(user_shingle)
    print(f"classified as background: {user_is_background}")
    assert not user_is_background, (
        "ACCEPTANCE FAILED: broadcast tech_spec/arch_plan content (user role) was wrongly classified as background "
        "-- this is the exact bug this fix corrects"
    )

    fg_text = user_msg.content
    stripped = index.strip_background(fg_text)
    assert broadcast_chunk in stripped, (
        "ACCEPTANCE FAILED: broadcast content did not survive strip_background on the real file_generator user message"
    )

    # 3. Real numbers: how much of file_generator's user message survives
    #    strip_background now, vs. the old (buggy) 37/5332 chars.
    old_survived_chars = 37
    old_survived_fraction = old_survived_chars / 5332
    new_survived_fraction = len(stripped) / len(fg_text)
    print()
    print(f"file_generator USER message: {len(fg_text)} chars -> {len(stripped)} chars survive strip_background")
    print(f"  new survival fraction: {new_survived_fraction:.2%} (stripped fraction: {1 - new_survived_fraction:.2%})")
    print(f"  old (buggy, pre-fix) survival fraction on this same trace: {old_survived_fraction:.2%} "
          f"({old_survived_chars}/5332 chars)")
    assert new_survived_fraction > 0.9, (
        f"ACCEPTANCE FAILED: expected the new fix to preserve the large majority of real user-message content, "
        f"got only {new_survived_fraction:.2%} survival"
    )

    sys_text = sys_msg.content
    sys_stripped = index.strip_background(sys_text)
    sys_stripped_fraction = 1 - len(sys_stripped) / len(sys_text)
    print()
    print(f"file_generator SYSTEM message: {len(sys_text)} chars -> {len(sys_stripped)} chars survive strip_background")
    print(f"  stripped fraction: {sys_stripped_fraction:.2%} (should stay ~100%, this is genuine boilerplate)")

    print()
    print(
        "ACCEPTANCE PASSED: real system-role boilerplate (_BASE_RULES) is background; "
        "real broadcast user-role handoff content (tech_spec/arch_plan) is NOT background and "
        "survives strip_background nearly intact."
    )


if __name__ == "__main__":
    main()
