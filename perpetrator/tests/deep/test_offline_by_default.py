"""Spec 4.8: zero network calls in the default analysis path -- a claimed
property, tested. Asserts the invariant on the pipeline functions directly.
`perp analyze` itself is covered separately, through the real CliRunner
path, by tests/test_cli.py::test_perp_analyze_without_deep_makes_zero_
network_calls -- the two are complementary, not redundant: this one pins
the invariant on the library, that one on the command."""
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from perpetrator.adapters import apply_outcome_policy, apply_transfer_policy
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.adapters.noob import noob_outcome_policy
from perpetrator.detectors import ContextCorruptionDetector, LoopDetector, merge_hypotheses
from perpetrator.extraction import extract_handoffs
from perpetrator.graph.builder import build_graph
from perpetrator.ingest import parse_trace_file

TRACE = Path(__file__).resolve().parents[3] / "research" / "week2" / "corpus" / "week2-fix-4-wordcount-inject.json"


@pytest.fixture
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the default analysis path made a network call -- spec 4.8 violated")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def test_the_default_analysis_path_makes_zero_network_calls(no_network):
    events = parse_trace_file(TRACE).events
    events = apply_outcome_policy(events, noob_outcome_policy)
    events = apply_transfer_policy(events, langgraph_transfer_policy)
    graph = build_graph(events, extract_handoffs(events))
    merged = merge_hypotheses(LoopDetector().detect(graph) + ContextCorruptionDetector().detect(graph))

    assert merged.corruption_candidates, "sanity: the pipeline really ran, it didn't no-op past the assertion"


def test_the_default_analysis_path_never_imports_the_deep_layer():
    """deep/__init__.py claims "nothing in this package is imported by the
    default analysis path". Tested as the actual runtime property -- run a
    real `perp analyze` (no --deep) in a FRESH interpreter and look at what
    landed in sys.modules -- rather than by grepping sources: a source scan
    both misses transitive edges and false-alarms on legitimate lazy imports
    inside functions. A fresh interpreter is required because any earlier
    test in this session may already have imported deep/."""
    probe = textwrap.dedent(
        f"""
        import sys
        from typer.testing import CliRunner
        from perpetrator.cli import app

        result = CliRunner().invoke(app, ["analyze", r"{TRACE}"])
        assert result.exit_code == 0, result.output
        print(sorted(m for m in sys.modules if m.startswith("perpetrator.deep")))
        """
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[]", f"deep/ was imported on the default path: {proc.stdout.strip()}"


def test_the_judge_never_leaks_into_the_default_path(no_network):
    import perpetrator.deep.anthropic  # noqa: F401
    import perpetrator.deep.judge  # noqa: F401
    import perpetrator.deep.nvidia  # noqa: F401
    import perpetrator.deep.openai_compat  # noqa: F401
    import perpetrator.detectors.context_corruption as d2

    source = Path(d2.__file__).read_text(encoding="utf-8")
    assert "perpetrator.deep" not in source, "D2 must not reach into the judge -- --deep is opt-in (spec 4.8)"
