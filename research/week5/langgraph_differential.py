"""Causal-attribution differential for the addressed-injection stand
(langgraph_chain_inject.py). The discipline is the Docker-404 lesson (week 2):
a downstream FAIL proves nothing about the injection unless a CONTROL run
without the injection PASSES. Otherwise the failure is background, not caused.

Binary bar (all three must hold):
  1. CONTROL (Fk delivered)      -> checker PASS, silent about Fk
  2. INJECTION (Fk cut)          -> checker FAIL naming Fk
  3. INJECTION minus CONTROL     == {Fk} exactly, nothing else

WHAT THIS PROVES, precisely. The checker here is deterministic preserved()
(the anchor ground truth itself), so a clean differential proves the INJECTION
MECHANISM is causally clean -- the cut removes exactly Fk, the control delivers
all 15 -- and NOT that an independent agent fails from losing Fk. The checker is
the measuring instrument, not a victim. A genuine §6 agent-failure demo needs an
LLM checker whose natural-language failure does NOT name Fk, plus this same
differential re-run live (an LLM checker previously gave 7/10 background FAILs on
the CrewAI stand -- exactly the noise this differential exists to catch).

    python research/week5/langgraph_differential.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from facts import FACTS, preserved  # noqa: E402

INJECT_FACT_ID = "F4"  # beryllium prism -- contentful, not a code string
_FULL = "\n".join(f"- {f['text']}" for f in FACTS)


def drop_fact(draft: str, fact_id: str) -> str:
    target = next(f["text"] for f in FACTS if f["id"] == fact_id)
    return "\n".join(line for line in draft.splitlines() if line.strip() != f"- {target}")


def checker(draft: str) -> tuple[str, list[str]]:
    """The downstream check. Deterministic == ground truth (see module docstring)."""
    present = preserved(draft)
    missing = [fid for fid in present if not present[fid]]
    return ("FAIL" if missing else "PASS"), missing


def main() -> None:
    c_verdict, c_missing = checker(_FULL)                       # control: Fk delivered
    i_verdict, i_missing = checker(drop_fact(_FULL, INJECT_FACT_ID))  # injection: Fk cut

    print(f"CONTROL   (no injection, {INJECT_FACT_ID} delivered):  checker_raw = {c_verdict} missing={c_missing}")
    print(f"INJECTION ({INJECT_FACT_ID} cut writer->checker):     checker_raw = {i_verdict} missing={i_missing}")
    diff = sorted(set(i_missing) - set(c_missing))
    print(f"differential (injection minus control): {diff}")

    clean = (c_verdict == "PASS" and not c_missing and i_verdict == "FAIL" and diff == [INJECT_FACT_ID])
    print(f"\nCAUSAL ATTRIBUTION {'CLEAN' if clean else 'DIRTY'}: "
          f"{'control silent, injection fails on exactly ' + INJECT_FACT_ID if clean else 'control is not silent -- background failure, fix before any demo'}")
    sys.exit(0 if clean else 1)


if __name__ == "__main__":
    main()
