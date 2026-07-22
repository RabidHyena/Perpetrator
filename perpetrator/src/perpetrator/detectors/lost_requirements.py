"""Traces which identifiers named by a failure's own text were dropped at
which handoff, per failure group -- the v1.0 core statement: "the failure's
own text names identifier X; X was first dropped at handoff A -> B".

Builds on detectors/candidates.py's vocabulary (candidate_id, lost_content_of)
and models.py's Event/RootCauseHypothesis, exactly as context_corruption.py
and cli.py already do. Pure and deterministic: no LLM, no network, no key
reads -- this module must never import perpetrator.deep.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from perpetrator.detectors.candidates import candidate_id, lost_content_of
from perpetrator.models import Event, RootCauseHypothesis

# Two identifier shapes only (README condition 2's "canonical form" --
# something with a lexical/structural anchor to detect, not paraphrased
# meaning). Kept as named constants deliberately: an identifier shape is not
# a tuning knob to grow ad hoc, it is a claim about what "the failure names
# an identifier" means.
#
# SNAKE_CASE_RE's leading char class is [A-Za-z_], not [A-Za-z]: measured
# defect (corpus validation, week2-run-8-expense.json failure group
# 94def9a7d2ce4a91) -- a letter-only leading class can't match the "_" that
# starts a dunder name, so the match starts one character late and produces
# a mid-token fragment instead of the real identifier ("__init__" ->
# "init__", "__main__" -> "main__", "__name__" -> "name__", each a string
# that does not exist anywhere in the source text as its own token).
# Allowing a leading underscore lets "__init__" and "_private_name" match
# whole. This does not change DOTTED_FILENAME_RE, whose leading class was
# already [A-Za-z_] -- "__init__.py" already matched correctly, and after
# this fix both "__init__" (snake) and "__init__.py" (dotted) are traced
# side by side for the same reason "test_core" and "test_core.py" already
# coexist for any name that is both a real identifier and a real filename
# stem -- an accepted cosmetic duplicate, not a bug.
SNAKE_CASE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9]*_[A-Za-z0-9_]+")
DOTTED_FILENAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.[a-z]{1,4}\b")

# Measured false positives, not a tuning knob -- kept short and each entry
# justified:
#   error_summary -- NoOB's report-envelope key (models.py's Event.outputs
#     wraps every failure's text in {"error_summary": ..., "report": ...});
#     it names the ENVELOPE, not a requirement lost from the trace, and
#     matches SNAKE_CASE_RE on every single failure text in the corpus.
#   e.g / i.e -- DOTTED_FILENAME_RE artifacts: both are genuine English
#     abbreviations, not filenames, but "e.g" and "i.e" satisfy the dotted
#     pattern (a single lowercase letter, a dot, 1-4 lowercase letters)
#     exactly as well as a real one-letter module name would.
STOPLIST = frozenset({"error_summary", "e.g", "i.e"})


def extract_identifiers(text: str) -> set[str]:
    """Every snake_case or dotted-filename identifier in `text`, lowercased,
    minus STOPLIST.

    Normalizes literal escaped newlines (the two-character sequence
    backslash-n, as found when a JSON string field was itself built from
    already-escaped text) and real newline characters to spaces before
    matching. Measured: without this, a `\\n`/`\n` glued directly to the
    following word (e.g. "```\\ndocker build...") produces polluting tokens
    like "ndocker", "nline", "nthe" once the backslash is stripped as a
    non-word character but the "n" is left stuck to the next word -- the
    normalization removes the "n" along with the backslash instead of
    leaving it behind.
    """
    normalized = text.replace("\\n", " ").replace("\n", " ")
    identifiers: set[str] = set()
    for pattern in (SNAKE_CASE_RE, DOTTED_FILENAME_RE):
        identifiers.update(m.group(0).lower() for m in pattern.finditer(normalized))
    return identifiers - STOPLIST


@dataclass(frozen=True)
class LostRequirement:
    """One identifier the failure's own text names that at least one
    candidate handoff in its group also lost -- v1.0's core statement,
    minus the "first dropped at A -> B" half rendered by first_drop_*."""

    identifier: str
    drop_count: int
    first_drop_candidate_id: str
    first_drop_from_agent: str | None
    first_drop_to_agent: str | None


def _source_sort_key(candidate: RootCauseHypothesis, events_by_id: Mapping[str, Event]) -> tuple[int, object, str]:
    """Sort key for "earliest drop": candidates whose source event
    (chain[0]) resolves in events_by_id sort by that event's t_start, ties
    broken by candidate_id (rule 5). A chain[0] absent from events_by_id
    sorts after every resolvable candidate rather than crashing or guessing
    a time -- the leading 0/1 bucket guarantees unresolvable candidates are
    never compared against a real t_start (a resolvable candidate's key
    always differs at that first element), so the placeholder in the
    unresolvable bucket's second slot is never actually compared to a
    datetime."""
    source_event = events_by_id.get(candidate.chain[0])
    if source_event is None:
        return (1, None, candidate_id(candidate))
    return (0, source_event.t_start, candidate_id(candidate))


def trace_lost_requirements(
    group: list[RootCauseHypothesis],
    failure_text: str,
    events_by_id: Mapping[str, Event],
) -> list[LostRequirement]:
    """A requirement is an identifier present in both extract_identifiers(
    failure_text) and extract_identifiers(lost_content_of(candidate)) for at
    least one candidate in `group` (rule 4). Its earliest drop is the
    matching candidate whose source event has the smallest t_start (rule 5).
    Output sorted by drop_count descending, then identifier, for a stable
    result independent of the group's own candidate order (rule 6). Empty
    failure text, no identifiers, or an empty group all fall out of the loop
    below with no matches -- no special-cased early return needed, no error
    (rule 7)."""
    failure_identifiers = extract_identifiers(failure_text)

    dropping_candidates: dict[str, list[RootCauseHypothesis]] = {}
    for candidate in group:
        lost_identifiers = extract_identifiers(lost_content_of(candidate))
        for identifier in failure_identifiers & lost_identifiers:
            dropping_candidates.setdefault(identifier, []).append(candidate)

    results = []
    for identifier, candidates in dropping_candidates.items():
        earliest = min(candidates, key=lambda c: _source_sort_key(c, events_by_id))
        source_event = events_by_id.get(earliest.chain[0])
        target_event = events_by_id.get(earliest.chain[1])
        results.append(LostRequirement(
            identifier=identifier,
            drop_count=len(candidates),
            first_drop_candidate_id=candidate_id(earliest),
            first_drop_from_agent=source_event.agent if source_event else None,
            first_drop_to_agent=target_event.agent if target_event else None,
        ))

    results.sort(key=lambda r: (-r.drop_count, r.identifier))
    return results
