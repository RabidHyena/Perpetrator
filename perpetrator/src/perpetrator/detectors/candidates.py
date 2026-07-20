"""D2's candidate vocabulary: how a corruption candidate is identified and
where its lost content lives.

Both functions encode knowledge about how context_corruption.py builds a
hypothesis -- the shape of `chain`, and which Evidence field carries the
lost material -- so they belong with the detector that produces them.

They lived in deep/prompt.py until the judge stopped being their only
consumer: report/ needs the same identity to pair a candidate with its
verdict, and the same lost-content accessor to render it. Keeping them
there forced report/ (which runs on the DEFAULT path) to import the opt-in
deep/ package, contradicting deep/__init__.py's own stated invariant.
"""
from __future__ import annotations

from perpetrator.models import RootCauseHypothesis

LOST_CONTENT_FIELD = "lost_content"


def candidate_id(candidate: RootCauseHypothesis) -> str:
    """Stable identifier for a candidate: the handoff's source->target event
    pair, exactly what chain[0]/chain[1] hold for every D2 hypothesis
    (context_corruption.py builds chain = [from] + path_from_to)."""
    return f"{candidate.chain[0]}->{candidate.chain[1]}"


def lost_content_of(candidate: RootCauseHypothesis) -> str:
    """The material D2 cited as lost (Task 3.4's Evidence field)."""
    return " ".join(e.quote for e in candidate.evidence if e.field == LOST_CONTENT_FIELD)
