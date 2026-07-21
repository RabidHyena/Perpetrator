"""D2's candidate vocabulary: how a corruption candidate is identified,
where its lost content lives, and which downstream failure it reaches.

Each piece encodes knowledge about how context_corruption.py builds a
hypothesis -- the shape of `chain`, which Evidence field carries the lost
material, which Evidence field names the failure it reached -- so it
belongs with the detector that produces it, not with a consumer.

candidate_id/lost_content_of lived in deep/prompt.py until the judge
stopped being their only consumer: report/ needs the same identity to pair
a candidate with its verdict, and the same lost-content accessor to render
it. Keeping them there forced report/ (which runs on the DEFAULT path) to
import the opt-in deep/ package, contradicting deep/__init__.py's own
stated invariant. failure_event_id_of/group_by_failure follow the same
rule: both cli.py (to judge per group) and report/ (to render per group)
need the same grouping.
"""
from __future__ import annotations

from perpetrator.models import RootCauseHypothesis

LOST_CONTENT_FIELD = "lost_content"
FAILURE_EVIDENCE_FIELDS = ("status", "outcome")


def candidate_id(candidate: RootCauseHypothesis) -> str:
    """Stable identifier for a candidate: the handoff's source->target event
    pair, exactly what chain[0]/chain[1] hold for every D2 hypothesis
    (context_corruption.py builds chain = [from] + path_from_to)."""
    return f"{candidate.chain[0]}->{candidate.chain[1]}"


def lost_content_of(candidate: RootCauseHypothesis) -> str:
    """The material D2 cited as lost (Task 3.4's Evidence field)."""
    return " ".join(e.quote for e in candidate.evidence if e.field == LOST_CONTENT_FIELD)


def failure_event_id_of(candidate: RootCauseHypothesis) -> str | None:
    """The downstream failure event this candidate reaches: the event_id of
    its first Evidence entry whose field is in FAILURE_EVIDENCE_FIELDS.
    context_corruption.py always attaches one; None covers a hypothetical
    third-party detector whose candidates omit it -- must not crash."""
    for e in candidate.evidence:
        if e.field in FAILURE_EVIDENCE_FIELDS:
            return e.event_id
    return None


def group_by_failure(
    candidates: list[RootCauseHypothesis],
) -> list[tuple[str | None, list[RootCauseHypothesis]]]:
    """Candidates partitioned by the failure event each one reaches, in
    first-appearance order of the failure id (same dict.fromkeys-style
    stable-order idiom used in detectors/merge.py), with each group's
    internal candidate order preserved. Candidates with no failure Evidence
    (failure_event_id_of is None) collect into a single group keyed None,
    ordered like any other group by where it first appears."""
    by_failure: dict[str | None, list[RootCauseHypothesis]] = {}
    for candidate in candidates:
        by_failure.setdefault(failure_event_id_of(candidate), []).append(candidate)
    return list(by_failure.items())
