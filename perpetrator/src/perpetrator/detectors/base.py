from __future__ import annotations

from typing import Protocol

from perpetrator.graph import CausalGraph
from perpetrator.models import RootCauseHypothesis


class Detector(Protocol):
    """The contract every detector satisfies (spec 4.5).

    Structural typing only: there is no entry-point registration and no
    plugin discovery mechanism today -- `perp analyze` imports and
    instantiates the two built-in detectors directly. Spec 4.5 describes
    third-party detectors shipping as separate pip packages registered via
    entry points; this Protocol is the interface such a mechanism would
    build on, not evidence that it exists."""

    name: str

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]: ...
