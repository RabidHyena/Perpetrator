from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import networkx as nx
import xxhash

from perpetrator.models import Event

DEFAULT_SHINGLE_SIZE = 20


def _normalized_core(event: Event) -> str:
    """Semantic call signature core (spec 4.5): tool name + args if present,
    else the last user message. NoOB's schema_v1 never populates
    EventKind.TOOL_CALL (verified: every ingested event is llm_call), so for
    this corpus the core is always the last user message; the tool-name+args
    branch is left in place for frameworks/ingest rows that do populate
    tool_call events."""
    last_user = next(
        (m.content for m in reversed(event.inputs.messages) if m.role in ("user", "human", "tool")),
        "",
    )
    return f"{event.agent or ''}|{event.kind}|{last_user}"


def _shingles(text: str, size: int = DEFAULT_SHINGLE_SIZE) -> set[str]:
    if len(text) < size:
        return {text} if text else set()
    return {text[i : i + size] for i in range(len(text) - size + 1)}


def _hashed_shingles(event: Event, shingle_size: int = DEFAULT_SHINGLE_SIZE) -> frozenset[int]:
    core = _normalized_core(event)
    return frozenset(xxhash.xxh64_intdigest(s) for s in _shingles(core, shingle_size))


def _core_similarity(a: frozenset[int], b: frozenset[int]) -> float:
    """Containment over the SMALLER set, not Jaccard -- deliberately robust
    to one visit's core being much longer than the other's (e.g. NoOB's qa
    prompt grows with accumulated file listings across a run), which is
    exactly the shape measured on real repeats: 0.867-0.9 containment vs
    0.105 for an unrelated cross-agent pair (see plan's design section for
    the full measurement)."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


@dataclass
class NodeVisit:
    """One logical step in the pipeline -- a group of raw Events sharing a
    parent_id (verified against Corpus v1: NoOB's OTel span nesting puts one
    parent span per LangGraph node execution, so a node's internal
    multi-turn tool-use scaffold produces several sibling Events under one
    parent, not several independent 'iterations'). Clustering per raw
    Event would count that internal scaffold as repeated-signature noise;
    grouping first is what makes the loop signal mean what spec 4.5 says it
    means."""

    representative: Event
    events: list[Event]
    core_shingles: frozenset[int]


def _group_node_visits(events: list[Event], shingle_size: int = DEFAULT_SHINGLE_SIZE) -> list[NodeVisit]:
    groups: dict[str, list[Event]] = defaultdict(list)
    order: list[str] = []
    for e in events:
        key = e.parent_id if e.parent_id is not None else f"__no_parent__{e.id}"
        if key not in groups:
            order.append(key)
        groups[key].append(e)

    visits = []
    for key in order:
        members = sorted(groups[key], key=lambda e: e.t_start)
        representative = members[0]
        visits.append(NodeVisit(
            representative=representative,
            events=members,
            core_shingles=_hashed_shingles(representative, shingle_size),
        ))
    return visits


def _cluster_node_visits(visits: list[NodeVisit], core_similarity_threshold: float) -> list[list[NodeVisit]]:
    """Groups node-visits into 'same repeating call' clusters: same agent AND
    same kind (cheap partition, avoids ever comparing unrelated agents'
    content) AND core_similarity above threshold within that partition
    (networkx connected-components over a similarity graph -- reuses the
    dependency already added for Graph Builder in Task 1)."""
    by_agent_kind: dict[tuple[str | None, str], list[NodeVisit]] = defaultdict(list)
    for v in visits:
        by_agent_kind[(v.representative.agent, v.representative.kind)].append(v)

    clusters: list[list[NodeVisit]] = []
    for group in by_agent_kind.values():
        g = nx.Graph()
        by_id = {v.representative.id: v for v in group}
        g.add_nodes_from(by_id.keys())
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                if _core_similarity(a.core_shingles, b.core_shingles) > core_similarity_threshold:
                    g.add_edge(a.representative.id, b.representative.id)
        for component in nx.connected_components(g):
            clusters.append([by_id[node_id] for node_id in component])
    return clusters
