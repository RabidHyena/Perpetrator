"""The false-positive control: redaction must leave every genuine technical
fact in the real killer-demo (addressed-injection chain_inject) substrate
untouched, IN THE ACTUAL FIELDS REPORTER WILL SERIALIZE -- not "somewhere in
the trace". Reuses the EXACT pipeline sequence
perpetrator/tests/deep/test_chain_inject_verdict.py already exercises
(copied verbatim from that file, verified against the real module
signatures), not a hand-built approximation.

Facts asserted below were confirmed present by an actual dry run of this
pipeline (not assumed): "beryllium" lands in the D2 candidate's
lost_content evidence quote AND the judge's reasoning; "Voss" (from "Elena
Voss") lands in a separate outputs evidence quote. narrative itself carries
no fact content (only event IDs and a transfer percentage), so no fact
assertion is made against it -- only byte-identity."""
from __future__ import annotations

import json
from pathlib import Path

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.chain_inject import chain_inject_outcome_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.deep.judge import judge_candidates
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file
from perpetrator.redact.boundary import redact_hypotheses, redact_verdict

ROOT = Path(__file__).resolve().parents[3]
TRACE = ROOT / "research" / "week5" / "langgraph_chain_inject_live_trace.json"
FIXTURE = ROOT / "research" / "week5" / "fixtures" / "chain_inject_verdict.json"


class _RecordedClient:
    """Same replay shape as test_chain_inject_verdict.py's RecordedClient."""

    def __init__(self, raw: str) -> None:
        self.raw = raw

    def complete(self, prompt: str) -> str:
        return self.raw


def _real_corruption_candidates() -> list:
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, chain_inject_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events, text_similarity_threshold=0.15))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))
    return merged.corruption_candidates


def test_real_killer_demo_facts_survive_redaction():
    candidates = _real_corruption_candidates()
    assert candidates, "D2 must produce at least one candidate on this trace"

    redacted = redact_hypotheses(candidates)

    for original, red in zip(candidates, redacted):
        assert red.narrative == original.narrative, "narrative must be byte-identical (no false positive)"
        for orig_ev, red_ev in zip(original.evidence, red.evidence):
            assert red_ev.quote == orig_ev.quote, "evidence quote must be byte-identical (no false positive)"

    all_quotes = " ".join(e.quote for h in redacted for e in h.evidence)
    assert "beryllium" in all_quotes.lower()
    assert "voss" in all_quotes.lower()


def test_real_judge_verdict_reasoning_survives_redaction():
    candidates = _real_corruption_candidates()
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    client = _RecordedClient(recorded["raw_response"])

    verdict = judge_candidates(
        candidates, recorded["failure_description"], client, model=recorded["model"]
    )
    assert verdict.ranked, "the recorded verdict must parse into a ranking"

    redacted = redact_verdict(verdict)

    for original, red in zip(verdict.ranked, redacted.ranked):
        assert red.reasoning == original.reasoning, "reasoning must be byte-identical (no false positive)"
    assert redacted.decisive == verdict.decisive
    joined_reasoning = " ".join(c.reasoning for c in redacted.ranked)
    assert "beryllium" in joined_reasoning.lower()
