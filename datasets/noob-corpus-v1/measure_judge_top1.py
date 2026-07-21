"""Measures whether the --deep LLM judge ranks the ground-truth corruption
candidate first within its failure group -- the P1 experiment.

This script makes NO live LLM call and needs NO API key by itself:
`--dry-run` exercises every offline step (pipeline, ground-truth rule,
grouping) and stops before a judge client is ever constructed. Actually
judging requires a real key in the environment (named by --judge-key-env /
the provider's default env var, e.g. NVIDIA_API_KEY) -- per this project's
established practice, that run is made by a human, never by an agent.

Subject trace: week2-fix-4-wordcount-inject.json, a fault-injection trace
(the same FAULT_INJECT=truncate_sa mechanism `verify_fault_inject.py`
documents for its sibling todo-inject trace, at a different ratio here).

GROUND-TRUTH RULE (computed from the trace itself, never a hardcoded event
id -- restated in _ground_truth_candidates' docstring):
  1. SOURCE: among all events with agent == "sa", the one with the longest
     output text (Event.outputs.flat_text()) -- SA's pre-truncation output.
     A trace can carry more than one "sa" event (e.g. an llm_call and a
     later decision that summarizes/forwards it); only the longest one can
     be what a prefix was cut FROM.
  2. TARGET: a D2 corruption candidate whose chain[0] is that SOURCE event
     and whose chain[1] is an event with agent == "architect", where the
     target event's input text (Event.inputs.flat_text()) contains, at some
     offset, an exact prefix of the source's output text at least PROBE_LEN
     (200) characters long -- the same probe technique `verify_fault_inject.py`
     uses to confirm a deterministic head-cut rather than a coincidental
     substring (a probe shorter than PROBE_LEN can't be located, so it never
     matches).
  3. The ground truth is whichever single D2 candidate satisfies both --
     if that set has zero or more than one member, the ground truth is
     AMBIGUOUS and the script refuses to guess: it prints why and exits 1.

Why the rule needs step 2's exact-prefix check, not just "source is SA's
longest event": measured independently on this trace, of the 30 D2
candidates in 2 failure groups (19, 11), exactly 3 are sa->architect
handoffs (confidences 0.812, 0.757, 0.455) -- so "the sa->architect
handoff" alone is ambiguous. Two of the three originate from SA's shorter
(1677-char) decision event; only one -- confidence 0.455, the LOWEST of
the three -- originates from SA's longer (1854-char) llm_call event, and
its target's input embeds an exact 463-char prefix of that event's output
(ratio 0.2497). That candidate is the unique ground truth this rule
selects, and its confidence is not the highest of the three: D2's own
confidence ordering does not surface it, which is exactly why the judge
needs to be measured.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.cli import _combined_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.detectors.candidates import candidate_id, failure_event_id_of, group_by_failure, lost_content_of
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.models import Event, RootCauseHypothesis

TRACE = Path(__file__).parent / "week2-fix-4-wordcount-inject.json"
PROBE_LEN = 200  # verify_fault_inject.py's own probe length


def _run_pipeline() -> tuple[list[RootCauseHypothesis], list[tuple[str | None, list[RootCauseHypothesis]]], dict[str, Event]]:
    """Parse -> outcome/transfer policies -> extract_handoffs -> build_graph
    -> D1+D2 -> merge_hypotheses -- exactly cli.py's `analyze` pipeline
    (same outcome policy, `_combined_outcome_policy`, imported from cli.py
    rather than reimplemented)."""
    parse_result = parse_trace_file(TRACE)
    events = apply_outcome_policy(parse_result.events, _combined_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    candidates = merged.corruption_candidates
    groups = group_by_failure(candidates)
    events_by_id = {e.id: e for e in events}
    return candidates, groups, events_by_id


def _embeds_exact_prefix(source_output: str, target_input: str) -> int:
    """Length of the longest exact prefix of source_output found at the
    offset where its first PROBE_LEN chars locate inside target_input; 0 if
    the probe isn't found at all. Mirrors verify_fault_inject.py's method:
    locate a short probe first (cheap), then extend the exact match forward
    from that offset as far as it holds (confirms a deterministic head-cut,
    not an arbitrary/random slice)."""
    probe = source_output[:PROBE_LEN]
    if not probe:
        return 0
    idx = target_input.find(probe)
    if idx == -1:
        return 0
    max_match = 0
    for n in range(len(probe), len(source_output) + 1):
        if target_input[idx : idx + n] == source_output[:n]:
            max_match = n
        else:
            break
    return max_match


def _ground_truth_candidates(
    candidates: list[RootCauseHypothesis], events_by_id: dict[str, Event]
) -> list[RootCauseHypothesis]:
    """Every D2 candidate matching the rule stated in the module docstring.
    Callers must check len(...) == 1 before trusting the result -- this
    function reports what the rule found, it does not itself decide
    ambiguity is fatal (main() does, so --dry-run can also inspect it)."""
    sa_events = [e for e in events_by_id.values() if e.agent == "sa"]
    if not sa_events:
        return []
    source = max(sa_events, key=lambda e: len(e.outputs.flat_text()))
    source_output = source.outputs.flat_text()

    matches = []
    for c in candidates:
        src_event = events_by_id.get(c.chain[0])
        tgt_event = events_by_id.get(c.chain[1])
        if src_event is None or tgt_event is None:
            continue
        if src_event.id != source.id or tgt_event.agent != "architect":
            continue
        if _embeds_exact_prefix(source_output, tgt_event.inputs.flat_text()) > 0:
            matches.append(c)
    return matches


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="Run every offline step and stop before the judge call")
    parser.add_argument(
        "--judge-provider", default="nvidia",
        help="nvidia (default) | openai | anthropic | any name + --judge-base-url for a custom OpenAI-compatible endpoint",
    )
    parser.add_argument("--judge-model", default=None, help="Override the provider's default model")
    parser.add_argument("--judge-base-url", default=None, help="OpenAI-compatible endpoint URL for a custom provider")
    parser.add_argument("--judge-key-env", default=None, help="Env var holding the API key (never the key itself)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # cli.py's main() reconfigures stdout to UTF-8 for the same reason: this
    # script prints candidate content, and Windows terminals can default to
    # a codepage that can't encode it.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    args = _parse_args(argv)
    candidates, groups, events_by_id = _run_pipeline()

    if not candidates:
        print("No D2 corruption candidates on this trace -- nothing to measure.", file=sys.stderr)
        return 1

    gt_matches = _ground_truth_candidates(candidates, events_by_id)
    if len(gt_matches) != 1:
        print(
            f"Ground-truth rule matched {len(gt_matches)} candidates (need exactly 1) -- "
            "the ground truth is ambiguous, measurement invalid, refusing to guess.",
            file=sys.stderr,
        )
        for c in gt_matches:
            print(f"  {candidate_id(c)}", file=sys.stderr)
        return 1
    gt = gt_matches[0]
    gt_id = candidate_id(gt)
    gt_failure_id = failure_event_id_of(gt)
    group_index = next(i for i, (fid, _) in enumerate(groups) if fid == gt_failure_id)
    gt_group = groups[group_index][1]

    print(f"Candidates: {len(candidates)}")
    print(f"Failure groups: {len(groups)}")
    print(f"Ground truth: candidate_id={gt_id} group={gt_failure_id} group_size={len(gt_group)}")
    print(f"Ground truth narrative: {gt.narrative}")
    print(f"Ground truth lost content (first 300 chars): {lost_content_of(gt)[:300]!r}")

    if args.dry_run:
        print("Group sizes:")
        for fid, group in groups:
            print(f"  {fid}: {len(group)}")
        print("--dry-run: stopping before the judge call (no API key touched).")
        return 0

    import typer

    from perpetrator.cli import _run_judge  # local import: keeps perpetrator.deep off --dry-run's path

    try:
        verdicts = _run_judge(candidates, args.judge_provider, args.judge_base_url, args.judge_model, args.judge_key_env)
    except typer.BadParameter as exc:
        print(f"Judge could not run: {exc}", file=sys.stderr)
        return 1

    verdict = verdicts[group_index]
    judged = next((jc for jc in verdict.ranked if jc.candidate_id == gt_id), None)
    group_size = len(gt_group)
    if judged is not None:
        rank_field = str(judged.rank)
        hit = judged.rank == 1
    else:
        # The judge did not rank the ground truth at all (abstention, or it
        # omitted the id from its answer). Printed as the literal token
        # "NR" rather than a numeric rank: an out-of-range number like
        # group_size + 1 (e.g. "20/19") still parses as a real, if poor,
        # rank to anyone who hasn't read this script -- and this line is
        # the one artifact a human pastes into a gate document without
        # rereading the source. "NR" cannot be misread that way.
        rank_field = "NR"
        hit = False
    top = min(verdict.ranked, key=lambda jc: jc.rank) if verdict.ranked else None

    print(f"Judge decisive={verdict.decisive} top_ranked={top.candidate_id if top else 'none (abstention)'}")

    # Per-group diagnostic: which failure mode a miss actually is -- a
    # truncated/partial ranking (fewer returned than the group holds) versus
    # a complete ranking that omits the ground truth outright, and whether
    # any returned id doesn't belong to the group at all (hallucinated).
    for i, (fid, group) in enumerate(groups):
        v = verdicts[i]
        group_ids = {candidate_id(c) for c in group}
        in_group = [jc for jc in v.ranked if jc.candidate_id in group_ids]
        hallucinated = [jc for jc in v.ranked if jc.candidate_id not in group_ids]
        print(
            f"Group {fid}: candidates={len(group)} returned={len(v.ranked)} "
            f"in-group={len(in_group)} hallucinated={len(hallucinated)} "
            f"decisive={v.decisive} abstention_reason={v.abstention_reason}"
        )
        if i == group_index:
            for jc in sorted(v.ranked, key=lambda jc: jc.rank):
                marker = "  <-- GROUND TRUTH" if jc.candidate_id == gt_id else ""
                print(f"  rank={jc.rank} semantic_relevance={jc.semantic_relevance} candidate_id={jc.candidate_id}{marker}")
                if jc is top or jc.candidate_id == gt_id:
                    print(f"    reasoning: {jc.reasoning}")
            print(f"RANKED: {len(v.ranked)}/{len(group)} in-group={len(in_group)} hallucinated={len(hallucinated)}")

    print(f"TOP1: {'hit' if hit else 'miss'} rank={rank_field}/{group_size} decisive={verdict.decisive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
