"""Tests for the ONE thing in this harness that must never be wrong: the
deterministic ground truth of loss.

The checker may be noisy, stochastic, even purely lexical -- its job is to
PRODUCE a failure event, not to establish truth. preserved() is what says what
was actually lost, and every causal claim of the killer demo rests on it. So it
gets tests and the checker does not.

Guiding rule: ground truth must never err in its OWN favour. Overcalling loss
(flagging something arguable) is tolerable; undercalling it -- certifying a
vanished fact as carried -- silently fabricates the very thing the demo claims
to have measured.

    research/week3/canary/.venv/Scripts/python.exe -m pytest research/week5/test_ground_truth.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from facts import FACTS, preserved


def test_the_number_survives_but_the_fact_is_gone_counts_as_DROPPED():
    """THE case that motivated this file. F1 is "weighs 3.2 KILOGRAMS". A
    paragraph that keeps the number 3.2 in a foreign context has NOT carried
    that fact -- the weight claim is gone. The first version of the anchors was
    bare "3.2" and would have called this preserved: ground truth erring in its
    own favour, which is the one failure mode that must be impossible here."""
    paragraph = "The Kestrel Mk-IV costs 3.2 euros and is a fine instrument."

    assert preserved(paragraph)["F1"] is False, "a bare number must not certify a fact that vanished"


def test_value_and_unit_present_but_describing_DIFFERENT_facts_is_DROPPED():
    """The case that survived the first fix. Anchors were ANDed but matched
    independently, anywhere: this text satisfies "3.2" and "kilogram" while the
    weight claim (3.2 kg) is gone -- the thing weighs 5. Value and unit must be
    bound ADJACENTLY or ground truth certifies a vanished fact."""
    paragraph = "The Kestrel costs 3.2 euros and weighs 5 kilograms."

    assert preserved(paragraph)["F1"] is False


def test_unrelated_number_and_unit_in_one_sentence_is_DROPPED():
    paragraph = "It ranges 47 stories high; a mile of cable is included."

    assert preserved(paragraph)["F2"] is False


def test_natural_paraphrase_is_not_invented_loss():
    """The opposite failure, and just as corrupting: an anchor tight enough to
    reject a foreign context must not manufacture loss out of harmless
    rewording. A demo built on invented loss would be as false as one built on
    missed loss."""
    assert preserved("It weighs 3.2 kg.")["F1"] is True
    assert preserved("It weighs 3.2 kilograms.")["F1"] is True
    assert preserved("a 47-mile maximum range")["F2"] is True
    assert preserved("Designed in 1987 by Elena Voss.")["F3"] is True, "either word order is the same fact"
    assert preserved("an 18-hour battery")["F8"] is True
    assert preserved("a 5-year warranty")["F15"] is True
    assert preserved("warranty of 5 years")["F15"] is True


def test_a_distorted_value_is_not_preservation():
    """13.2 is not 3.2; 1947 is not 47. Substring anchors matched inside both
    and scored two mangled facts as carried intact (verified against the first
    version). Boundaries make that impossible."""
    paragraph = "It weighs 13.2 kilograms and reaches 1947 miles."

    result = preserved(paragraph)

    assert result["F1"] is False
    assert result["F2"] is False


def test_partial_facts_are_losses_not_passes():
    """F3 is "designed by Elena Voss in 1987". Half of it is a partial loss,
    and partial loss is loss -- all anchors must match, never any."""
    assert preserved("Designed by Elena Voss, this rangefinder is excellent.")["F3"] is False
    assert preserved("Introduced in 1987, this rangefinder is excellent.")["F3"] is False
    assert preserved("Designed by Elena Voss in 1987, it is excellent.")["F3"] is True


def test_both_spellings_of_a_varying_unit_count_as_carried():
    """The metres/meters landmine, from the other side: the writer's natural
    American spelling must never register as loss. Measured on run 1 of the
    first measurement -- the writer wrote "47 meters" and the fact was plainly
    carried. Units that can vary are matched on a stem that accepts both."""
    assert preserved("It reaches 47 miles and weighs 3.2 kg.")["F2"] is True
    assert preserved("It reaches a 47 mile range; weighs 3.2 kilograms.")["F2"] is True


def test_a_faithful_paragraph_preserves_every_fact():
    """The negative control: if ground truth cried loss on a paragraph that
    states everything, every measured 'loss rate' would be noise."""
    full = " ".join(f["text"] for f in FACTS)

    assert all(preserved(full).values()), "a paragraph containing every fact verbatim must show zero loss"


def test_an_empty_paragraph_loses_everything():
    assert not any(preserved("").values())
