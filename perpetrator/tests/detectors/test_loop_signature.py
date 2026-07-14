from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.detectors.loop import (
    _cluster_node_visits,
    _core_similarity,
    _group_node_visits,
    _hashed_shingles,
    _normalized_core,
    _shingles,
)


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None, user_msg: str = "") -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    messages = [PayloadMessage(role="user", content=user_msg)] if user_msg else []
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=messages), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_normalized_core_uses_agent_kind_and_last_user_message():
    e = _event("a", "qa", 0, user_msg="run the tests")
    core = _normalized_core(e)
    assert "qa" in core
    assert "run the tests" in core


def test_shingles_tiles_text_into_fixed_size_windows():
    # distinct characters so sliding windows are pairwise distinct -- a run
    # of one repeated character (e.g. "A" * 25) would collapse all 6
    # windows to the same string and the set would wrongly report len 1
    s = _shingles("ABCDEFGHIJKLMNOPQRSTUVWXY", size=20)
    assert len(s) == 6  # 25 - 20 + 1 sliding windows


def test_shingles_of_short_text_returns_whole_text_as_one_shingle():
    s = _shingles("short", size=20)
    assert s == {"short"}


def test_core_similarity_is_containment_over_smaller_set():
    a = _hashed_shingles(_event("a", "qa", 0, user_msg="X" * 100))
    # b shares a's content as a prefix, plus 500 extra unique chars appended
    b = _hashed_shingles(_event("b", "qa", 100, user_msg="X" * 100 + "Y" * 500))
    similarity = _core_similarity(a, b)
    assert similarity > 0.9  # nearly all of a's (smaller) shingles are found in b


def test_core_similarity_is_low_for_unrelated_text():
    a = _hashed_shingles(_event("a", "qa", 0, user_msg="X" * 100))
    b = _hashed_shingles(_event("b", "code_fixer", 0, user_msg="Z" * 100))
    assert _core_similarity(a, b) < 0.1


def test_group_node_visits_collapses_events_sharing_a_parent_id():
    # simulates NoOB's qa_node internal ReAct scaffold: 3 raw Events, one parent span
    e1 = _event("s1", "qa", 0, parent_id="qa-visit-1", user_msg="ctx")
    e2 = _event("s2", "qa", 5, parent_id="qa-visit-1", user_msg="ctx")
    e3 = _event("s3", "qa", 10, parent_id="qa-visit-1", user_msg="ctx")
    visits = _group_node_visits([e1, e2, e3])
    assert len(visits) == 1
    assert visits[0].representative.id == "s1"  # earliest by t_start
    assert len(visits[0].events) == 3


def test_group_node_visits_keeps_separate_parent_ids_as_separate_visits():
    e1 = _event("s1", "qa", 0, parent_id="qa-visit-1", user_msg="ctx")
    e2 = _event("s2", "qa", 100, parent_id="qa-visit-2", user_msg="ctx")
    visits = _group_node_visits([e1, e2])
    assert len(visits) == 2


def test_group_node_visits_treats_events_without_parent_id_as_their_own_visit():
    e1 = _event("s1", "ba", 0)
    visits = _group_node_visits([e1])
    assert len(visits) == 1
    assert visits[0].representative.id == "s1"


def test_cluster_node_visits_groups_same_agent_similar_core_and_separates_others():
    stable_prefix = "Stack: python\n\nArchitecture:\n" + ("X" * 200)
    v1 = _group_node_visits([_event("a", "qa", 0, user_msg=stable_prefix + "round1 findings")])[0]
    v2 = _group_node_visits([_event("b", "qa", 300, user_msg=stable_prefix + "round2 different findings entirely")])[0]
    v3 = _group_node_visits([_event("c", "code_fixer", 150, user_msg="fix the bug in main.py")])[0]

    clusters = _cluster_node_visits([v1, v2, v3], core_similarity_threshold=0.4)

    qa_cluster = next(c for c in clusters if len(c) == 2)
    assert {v.representative.id for v in qa_cluster} == {"a", "b"}
    assert any(len(c) == 1 and c[0].representative.id == "c" for c in clusters)
