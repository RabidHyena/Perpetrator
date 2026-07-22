"""Unit tests for detectors/lost_requirements.py, plus the load-bearing
corpus validation test (measured, not tuned -- see the module docstring
above the validation test below and task-1-report.md for the full numbers).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from perpetrator.detectors.lost_requirements import (
    STOPLIST,
    LostRequirement,
    extract_identifiers,
    trace_lost_requirements,
)
from perpetrator.models import Event, EventKind, Evidence, Payload, RootCauseHypothesis


def _event(event_id: str, agent: str | None, offset: int) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok", outcome=None,
    )


def _candidate(chain: list[str], lost_content: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=chain,
        failure_type="context_corruption",
        confidence=0.5,
        narrative="lossy handoff",
        evidence=[Evidence(event_id=chain[0], quote=lost_content, field="lost_content")],
        detector="context_corruption",
    )


# --- extract_identifiers ---

def test_normalizes_literal_backslash_n_before_extracting():
    # measured lesson: a literal "\n" glued to the next word (as found when a
    # JSON string field carries already-escaped text) must not survive as
    # part of an identifier token -- "\ndocker" must not yield "ndocker".
    text = "```\\ndocker build -t stopwords.py\\nline\\nthe rest"
    identifiers = extract_identifiers(text)
    assert "ndocker" not in identifiers
    assert "nline" not in identifiers
    assert "nthe" not in identifiers
    assert "stopwords.py" in identifiers


def test_normalizes_real_newlines_before_extracting():
    text = "stopwords.py\nexclude_stopwords"
    identifiers = extract_identifiers(text)
    assert identifiers == {"stopwords.py", "exclude_stopwords"}


def test_extracts_snake_case_identifiers():
    assert extract_identifiers("uses exclude_stopwords and process_text here") == {
        "exclude_stopwords", "process_text",
    }


def test_leading_underscore_dunder_names_match_whole_not_mid_token():
    # measured defect (corpus validation, week2-run-8-expense.json group
    # 94def9a7d2ce4a91): a snake_case shape requiring a leading LETTER splits
    # "__init__" mid-token -- the leading "[A-Za-z]" can't match "_", so the
    # match starts at the first letter after it, yielding "init__" (and
    # likewise "main__", "name__" for __main__/__name__). Those are garbage:
    # they don't exist anywhere in the source text as their own token.
    identifiers = extract_identifiers("if __name__ == '__main__': call __init__ then _private_name")
    assert identifiers == {"__name__", "__main__", "__init__", "_private_name"}
    assert "init__" not in identifiers
    assert "main__" not in identifiers
    assert "name__" not in identifiers


def test_extracts_dotted_filename_identifiers():
    assert extract_identifiers("edit cli.py and processor.py please") == {"cli.py", "processor.py"}


def test_dotted_pattern_ignores_plain_prose_and_version_numbers():
    # no underscore, no dot -> not snake_case; a leading digit before the dot
    # -> not a dotted filename (must start with a letter or underscore)
    assert extract_identifiers("please fix the bug in the docker image v1.55 today") == set()


def test_identifiers_are_lowercased():
    # the dotted-filename pattern's extension group is [a-z]{1,4} (lowercase
    # only, verbatim from the brief) -- "PY" would not match at all, so this
    # exercises lowercasing on a realistic mixed-case module name instead.
    assert extract_identifiers("Processor.py and Exclude_Stopwords") == {"processor.py", "exclude_stopwords"}


def test_stoplist_excludes_error_summary_and_abbreviations():
    text = "error_summary contains the report, e.g. see stopwords.py, i.e. the real module"
    identifiers = extract_identifiers(text)
    assert "error_summary" not in identifiers
    assert "e.g" not in identifiers
    assert "i.e" not in identifiers
    assert "stopwords.py" in identifiers


def test_stoplist_constant_is_the_documented_minimum():
    assert {"error_summary", "e.g", "i.e"} <= STOPLIST


def test_extract_identifiers_empty_text_returns_empty_set():
    assert extract_identifiers("") == set()


# --- trace_lost_requirements ---

def test_empty_group_returns_empty_list():
    assert trace_lost_requirements([], "mentions stopwords.py", {}) == []


def test_empty_failure_text_returns_empty_list():
    group = [_candidate(["a", "b"], "stopwords.py was lost here")]
    events_by_id = {"a": _event("a", "sa", 0), "b": _event("b", "architect", 1)}
    assert trace_lost_requirements(group, "", events_by_id) == []


def test_no_shared_identifiers_returns_empty_list():
    group = [_candidate(["a", "b"], "totally unrelated content here")]
    events_by_id = {"a": _event("a", "sa", 0), "b": _event("b", "architect", 1)}
    assert trace_lost_requirements(group, "the failure mentions stopwords.py", events_by_id) == []


def test_requirement_present_in_failure_and_at_least_one_candidates_lost_content():
    group = [
        _candidate(["a", "b"], "stopwords.py was dropped here"),
        _candidate(["c", "d"], "nothing relevant here"),
    ]
    events_by_id = {
        "a": _event("a", "sa", 0), "b": _event("b", "architect", 1),
        "c": _event("c", "architect", 2), "d": _event("d", "qa", 3),
    }
    result = trace_lost_requirements(group, "the report names stopwords.py", events_by_id)
    assert result == [LostRequirement(
        identifier="stopwords.py", drop_count=1,
        first_drop_candidate_id="a->b", first_drop_from_agent="sa", first_drop_to_agent="architect",
    )]


def test_earliest_drop_picked_by_smallest_source_t_start():
    # two candidates both lose stopwords.py; "later" sources at offset 10,
    # "earlier" at offset 0 -- the earlier one must win regardless of group order
    group = [
        _candidate(["later", "b"], "stopwords.py"),
        _candidate(["earlier", "d"], "stopwords.py"),
    ]
    events_by_id = {
        "later": _event("later", "sa", 10), "b": _event("b", "architect", 11),
        "earlier": _event("earlier", "sa", 0), "d": _event("d", "qa", 1),
    }
    result = trace_lost_requirements(group, "names stopwords.py", events_by_id)
    assert len(result) == 1
    assert result[0].first_drop_candidate_id == "earlier->d"
    assert result[0].drop_count == 2


def test_earliest_drop_tie_broken_by_candidate_id():
    # identical t_start on both sources -- candidate_id ("a->b" < "c->d")
    # must decide deterministically, not source order in the group
    group = [
        _candidate(["c", "d"], "stopwords.py"),
        _candidate(["a", "b"], "stopwords.py"),
    ]
    events_by_id = {
        "c": _event("c", "sa", 0), "d": _event("d", "architect", 1),
        "a": _event("a", "sa", 0), "b": _event("b", "architect", 1),
    }
    result = trace_lost_requirements(group, "names stopwords.py", events_by_id)
    assert result[0].first_drop_candidate_id == "a->b"


def test_unknown_source_event_id_sorts_last_and_does_not_crash():
    # "ghost" is not in events_by_id at all -- must not be picked as
    # earliest and must not raise, even though it has the smaller offset
    # among the *known* events (there is none here at all for it)
    group = [
        _candidate(["ghost", "b"], "stopwords.py"),
        _candidate(["known", "d"], "stopwords.py"),
    ]
    events_by_id = {"known": _event("known", "sa", 5), "d": _event("d", "architect", 6)}
    result = trace_lost_requirements(group, "names stopwords.py", events_by_id)
    assert len(result) == 1
    assert result[0].first_drop_candidate_id == "known->d"
    assert result[0].first_drop_from_agent == "sa"
    assert result[0].drop_count == 2


def test_output_sorted_by_drop_count_descending_then_identifier():
    group = [
        _candidate(["a", "b"], "cli.py"),
        _candidate(["c", "d"], "stopwords.py"),
        _candidate(["e", "f"], "stopwords.py"),
    ]
    events_by_id = {
        "a": _event("a", "sa", 0), "b": _event("b", "architect", 1),
        "c": _event("c", "sa", 2), "d": _event("d", "architect", 3),
        "e": _event("e", "sa", 4), "f": _event("f", "architect", 5),
    }
    result = trace_lost_requirements(group, "names cli.py and stopwords.py", events_by_id)
    assert [r.identifier for r in result] == ["stopwords.py", "cli.py"]


# --- the load-bearing corpus validation test ---

CORPUS = Path(__file__).parent.parent.parent.parent / "datasets" / "noob-corpus-v1"
FAILURE_EVENT_ID = "fdbd0888ebc1fa7e"


def _run_pipeline():
    """Same real pipeline test_context_corruption_corpus_v1.py and cli.py's
    analyze() both run: parse -> outcome + transfer policies -> extract_handoffs
    -> build_graph -> D1+D2 -> merge -> group_by_failure."""
    from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
    from perpetrator.adapters.langgraph import langgraph_transfer_policy
    from perpetrator.cli import _combined_outcome_policy
    from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
    from perpetrator.detectors.candidates import group_by_failure
    from perpetrator.extraction import extract_handoffs
    from perpetrator.graph.builder import build_graph
    from perpetrator.ingest import parse_trace_file

    parse_result = parse_trace_file(CORPUS / "week2-fix-4-wordcount-inject.json")
    events = apply_outcome_policy(parse_result.events, _combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    groups = group_by_failure(merged.corruption_candidates)
    events_by_id = {e.id: e for e in events}
    return groups, events_by_id


def test_traces_lost_requirements_on_the_fix4_wordcount_inject_corpus_group():
    """Task 1's central claim, measured (not tuned) on the fault-injection
    trace behind this project's killer demo: week2-fix-4-wordcount-inject.json
    injects a truncation at the sa -> architect handoff, and the downstream
    qa failure report (event fdbd0888ebc1fa7e) names, in its own text, four
    identifiers that a controller-run experiment (throwaway script, not
    productized until this task) found dropped at exactly that handoff for
    3 of 4: cli.py, processor.py, stopwords.py (the 4th, exclude_stopwords,
    was not measured to first-drop there in that experiment).

    Measured HERE, after this module's \\n-normalization (which the
    pre-productization experiment did not apply -- see the module docstring),
    on the real failing event's own output text
    (Event.outputs.flat_text(), not D2's content-free status=/outcome=
    Evidence quote -- cli.py's _generic_failure_description reads the same
    field for the same reason): the pinned set below is the full measured
    result of trace_lost_requirements on this group, not a hand-picked
    subset. Identifiers beyond the four named in the failure text's prose
    (e.g. process_text, appearing in the same paragraph) are asserted by
    membership, not excluded -- the brief's own instruction, since the
    normalization step can surface additional real identifiers the
    pre-normalization experiment's cruder token set did not include.
    """
    groups, events_by_id = _run_pipeline()
    group = next(g for fid, g in groups if fid == FAILURE_EVENT_ID)
    failing_event = events_by_id[FAILURE_EVENT_ID]
    failure_text = failing_event.outputs.flat_text()

    result = trace_lost_requirements(group, failure_text, events_by_id)
    traced_identifiers = {r.identifier for r in result}

    named = {"stopwords.py", "processor.py", "cli.py", "exclude_stopwords"}
    assert named <= traced_identifiers, (
        f"expected all 4 failure-named identifiers to be traced as lost requirements, got {traced_identifiers}"
    )

    by_identifier = {r.identifier: r for r in result}
    sa_architect_hits = 0
    for identifier in named:
        req = by_identifier[identifier]
        from_agent = req.first_drop_from_agent
        to_agent = req.first_drop_to_agent
        if from_agent == "sa" and to_agent == "architect":
            sa_architect_hits += 1
    assert sa_architect_hits >= 3, (
        f"expected >=3 of the 4 named identifiers to first-drop at sa -> architect, "
        f"got {sa_architect_hits}: "
        f"{ {i: (by_identifier[i].first_drop_from_agent, by_identifier[i].first_drop_to_agent) for i in named} }"
    )


def test_expense_corpus_group_emits_no_mid_dunder_garbage():
    """Measured defect (corpus validation, Task 4): week2-run-8-expense.json's
    failure group 94def9a7d2ce4a91 names __init__/__main__/__name__ in its
    lost content, and before the leading-underscore fix SNAKE_CASE_RE (its
    leading char class required a letter) matched only the mid-token
    fragments init__/main__/name__ -- 3 of that group's 9 rendered rows,
    none of which exist anywhere in the source text as their own token.
    This is a straight regression guard on the real corpus data, not a
    synthetic reproduction: it must find zero mid-dunder garbage identifiers
    in the group's full traced output."""
    from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
    from perpetrator.adapters.langgraph import langgraph_transfer_policy
    from perpetrator.cli import _combined_outcome_policy
    from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
    from perpetrator.detectors.candidates import group_by_failure
    from perpetrator.extraction import extract_handoffs
    from perpetrator.graph.builder import build_graph
    from perpetrator.ingest import parse_trace_file

    parse_result = parse_trace_file(CORPUS / "week2-run-8-expense.json")
    events = apply_outcome_policy(parse_result.events, _combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    groups = group_by_failure(merged.corruption_candidates)
    events_by_id = {e.id: e for e in events}

    expense_failure_id = "94def9a7d2ce4a91"
    group = next(g for fid, g in groups if fid == expense_failure_id)
    failure_text = events_by_id[expense_failure_id].outputs.flat_text()

    result = trace_lost_requirements(group, failure_text, events_by_id)
    traced_identifiers = {r.identifier for r in result}

    assert traced_identifiers.isdisjoint({"init__", "main__", "name__"}), (
        f"mid-dunder garbage identifiers leaked into the traced output: {traced_identifiers}"
    )
    assert {"__init__", "__init__.py"} <= traced_identifiers, (
        "the whole dunder name (bare and dotted forms) must still be traced now that it matches correctly, "
        f"got {traced_identifiers}"
    )
