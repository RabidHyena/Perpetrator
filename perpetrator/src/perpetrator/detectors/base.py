from __future__ import annotations

from typing import Protocol

from perpetrator.graph import CausalGraph
from perpetrator.models import RootCauseHypothesis


class Detector(Protocol):
    """Plugin interface (spec 4.5) -- third-party detectors register via
    entry points as separate pip packages; this Protocol is the contract."""

    name: str

    def detect(self, graph: CausalGraph) -> list[RootCauseHypothesis]: ...
