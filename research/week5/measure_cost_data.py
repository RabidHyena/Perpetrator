"""D3 (cost anomaly) hard data gate -- run BEFORE any D3 code exists.

Answers exactly two questions, per the Week 5 framing:
  (a) Is cost_usd present in Corpus v1 traces at all, and is it plausible?
  (b) Does cost (or any usable proxy) give a NON-DEGENERATE distribution per
      agent-pair type -- or does D3 hit the same wall that killed D2's
      baseline-anomaly discriminator (spec 4.5 point 5: median=1.0, MAD~0.01)?

Question (b) is the one that matters: Week 4 already proved that a
baseline-relative method on degenerate distributions produces false anomalies,
and that this is a property of the DATA, not of the threshold.
"""
from __future__ import annotations

import collections
import json
import statistics
from pathlib import Path

from perpetrator.ingest import parse_trace_file

CORPUS = Path(__file__).resolve().parents[2] / "research" / "week2" / "corpus"


def main() -> None:
    traces = sorted(CORPUS.glob("week2-*.json"))
    total = 0
    with_cost = 0
    with_tokens = 0
    unreliable = 0
    max_tokens_seen: collections.Counter[str] = collections.Counter()
    tokens_out: list[int] = []
    per_agent: dict[str, list[int]] = collections.defaultdict(list)
    attr_keys: collections.Counter[str] = collections.Counter()

    for trace in traces:
        for e in parse_trace_file(trace).events:
            total += 1
            with_cost += e.cost_usd is not None
            with_tokens += e.tokens_out is not None
            unreliable += e.tokens_unreliable
            max_tokens_seen[str(e.attrs.get("gen_ai.request.max_tokens"))] += 1
            for k in e.attrs:
                attr_keys[k] += 1
            if e.tokens_out is not None:
                tokens_out.append(e.tokens_out)
                per_agent[e.agent or "unknown"].append(e.tokens_out)

    cost_like = sorted(k for k in attr_keys if any(t in k.lower() for t in ("cost", "usd", "price")))

    print(f"traces={len(traces)} events={total}")
    print(f"(a) cost_usd present: {with_cost}/{total}")
    print(f"(a) cost-like attribute keys in raw spans: {cost_like or 'NONE'}  (of {len(attr_keys)} distinct keys)")
    print(f"(b) tokens_out present: {with_tokens}/{total}; flagged unreliable: {unreliable}")
    print(f"(b) gen_ai.request.max_tokens values: {dict(max_tokens_seen)}")
    if tokens_out:
        print(f"(b) tokens_out: min={min(tokens_out)} median={statistics.median(tokens_out)} max={max(tokens_out)}")
    print("(b) per-agent tokens_out distribution (the D3 baseline would need this to be non-degenerate):")
    for agent, values in sorted(per_agent.items()):
        med = statistics.median(values)
        mad = statistics.median([abs(v - med) for v in values]) if len(values) > 1 else 0.0
        print(f"    {agent:16s} n={len(values):3d} median={med:12.1f} MAD={mad:12.1f}")

    verdict = "OPEN" if with_cost > 0 else "CLOSED"
    print(f"\nGATE: {verdict} -- {'cost data exists, proceed to (b) analysis' if with_cost else 'no cost data in Corpus v1; D3 cannot be validated against this corpus'}")


if __name__ == "__main__":
    main()
