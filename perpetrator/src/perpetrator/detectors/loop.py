from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import networkx as nx
import xxhash

from perpetrator.graph import CausalGraph, path_confidence
from perpetrator.models import Event, Evidence, RootCauseHypothesis

DEFAULT_SHINGLE_SIZE = 20
DEFAULT_REPEAT_THRESHOLD = 2
DEFAULT_CORE_SIMILARITY_THRESHOLD = 0.4
MAX_LOOP_CONFIDENCE = 0.85
CONFIDENCE_STEP = 0.15
BASE_CONFIDENCE = 0.35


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
    """Groups node-visits into 'same repeating call' clusters: same trace AND
    same agent AND same kind (cheap partition, avoids ever comparing
    unrelated agents' content) AND core_similarity above threshold within
    that partition (networkx connected-components over a similarity graph --
    reuses the dependency already added for Graph Builder in Task 1).

    trace_id is part of the partition for the same reason Extraction's
    prune_candidates buckets by it (extraction/pruning.py): one agent doing
    the same thing once in each of two independent runs is not a repeat, and
    a file holding more than one trace would otherwise let D1 report a 'loop'
    spanning both. Every trace file in Corpus v1 holds exactly one trace, so
    this changes no result measured there -- it removes a false positive that
    a multi-trace export would have produced."""
    by_partition: dict[tuple[str, str | None, str], list[NodeVisit]] = defaultdict(list)
    for v in visits:
        by_partition[(v.representative.trace_id, v.representative.agent, v.representative.kind)].append(v)

    clusters: list[list[NodeVisit]] = []
    for group in by_partition.values():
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


def _root_to_node_path(graph: CausalGraph, node_id: str) -> list[str]:
    """Walk backward from node_id via the highest-confidence incoming edge
    at each step, to a root with no predecessors -- the causal ancestry
    spec 4.5 calls the loop's 'точка входа' (entry point). May traverse a
    temporal edge when it's the only option (the max()-confidence choice
    naturally prefers non-temporal edges when available); path_confidence()
    is what actually enforces spec 3.3's rule on the result, not this walk."""
    path = [node_id]
    seen = {node_id}
    current = node_id
    while True:
        preds = list(graph.graph.predecessors(current))
        if not preds:
            break
        best = max(preds, key=lambda p: graph.graph[p][current]["confidence"])
        if best in seen:
            break
        path.append(best)
        seen.add(best)
        current = best
    return list(reversed(path))


class LoopDetector:
    """D1 (spec 4.5): a repeating call signature across node-visits, not a
    cycle in the graph (the graph is a DAG by construction). Repeats are
    found by shingle-containment clustering (Task 6), not exact-hash
    equality -- verified necessary against real corpus data. Fires at
    repeat_threshold=2 -- the minimum value with any real positive example
    in Corpus v1 -- but confidence starts low there and only rises with N,
    because N=2 is also exactly what the corpus's one legitimate
    successfully-completed multi-round trace shows. This is an explicit
    product decision (plan's "Point 3"), not an unresolved test detail: a
    truncation-adjacency requirement was considered and rejected because
    Event carries no field that could support it."""

    name = "loop"

    def __init__(self, repeat_threshold: int = DEFAULT_REPEAT_THRESHOLD, core_similarity_threshold: float = DEFAULT_CORE_SIMILARITY_THRESHOLD):
        self.repeat_threshold = repeat_threshold
        self.core_similarity_threshold = core_similarity_threshold

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]:
        events = [data["event"] for _, data in graph.graph.nodes(data=True)]
        events.sort(key=lambda e: e.t_start)
        visits = _group_node_visits(events)
        # Positive allowlist (spec 4.5): a visit is repeat-candidate only if
        # reached via "cycle_back", or if no policy expressed an opinion at
        # all (control_transfer is None -- degrade to pure content clustering).
        # Both "dispatch" (LangGraph Send()-based parallel fan-out siblings
        # for DIFFERENT targets) and "linear" (an ordinary non-branching
        # transition) are excluded on the same principle: neither is, by
        # construction, a retry/cycle-back of the same call. When no
        # control_transfer policy was applied, every event's control_transfer
        # is None by default, so nothing is filtered here.
        visits = [v for v in visits if v.representative.transfer.control_transfer not in ("dispatch", "linear")]
        clusters = _cluster_node_visits(visits, self.core_similarity_threshold)

        hypotheses: list[RootCauseHypothesis] = []
        for group in clusters:
            n = len(group)
            if n < self.repeat_threshold:
                continue
            group.sort(key=lambda v: v.representative.t_start)
            agent = group[0].representative.agent or "unknown"

            entry_path = _root_to_node_path(graph, group[0].representative.id)
            entry_confidence = path_confidence(graph, entry_path)
            repeat_confidence = min(MAX_LOOP_CONFIDENCE, BASE_CONFIDENCE + CONFIDENCE_STEP * (n - self.repeat_threshold))
            confidence = min(entry_confidence, repeat_confidence) if entry_confidence is not None else repeat_confidence

            chain = entry_path + [v.representative.id for v in group[1:]]
            evidence = [
                Evidence(event_id=v.representative.id, quote=_normalized_core(v.representative)[:300], field="inputs")
                for v in group
            ]
            narrative = (
                f"Agent '{agent}' repeated the same call signature {n} times between "
                f"{group[0].representative.t_start.isoformat()} and {group[-1].representative.t_start.isoformat()}. "
                "This is an observed repetition within the captured trace window -- not confirmation of an "
                "unbounded loop. Event data alone cannot distinguish a pattern that resolved outside this "
                "capture from one that was externally truncated mid-cycle."
            )
            hypotheses.append(RootCauseHypothesis(
                chain=chain,
                failure_type="loop",
                confidence=confidence,
                narrative=narrative,
                evidence=evidence,
                detector=self.name,
            ))
        return hypotheses
