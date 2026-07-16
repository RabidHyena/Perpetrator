"""Ground truth for the organic-loss measurement -- deliberately stdlib-only.

This module has NO dependency on crewai, litellm, or any LLM machinery, and it
must stay that way. It is the one piece the killer demo's causal claim rests
on: what was actually lost. Keeping it framework-free means it can be tested in
the project's normal environment, fast, with no network and no agent runtime --
and it makes the separation structural rather than a matter of discipline: the
thing that establishes truth cannot accidentally start consulting the thing
that produces failures.

FACT COUNT: 15, raised from 5 after the first measurement returned 0/10 loss.
That 0/10 measured nothing: 5 short facts fit into "2-3 sentences" with room to
spare (the writer's output ran 243-285 chars), so there was no compression and
no opportunity to lose anything -- the experiment did not test its own
hypothesis. 15 is what real summarization pipelines actually compress. ONE
parameter moved, in the direction of REALISM: the model, the writer's
instruction, and the chain are unchanged. Deliberately NOT done, because it
would manufacture the result rather than observe it: squeezing to one sentence,
switching to a weaker model, capping tokens.

No fact below uses vocabulary with US/UK orthographic variance (no metre,
litre, colour, aluminium). The first fact set was written with British
"metres"; nemotron naturally writes "meters", and the checker -- obeying the
instruction "a fact counts as stated only if its specific details appear" --
called that fact MISSING on 8 of 10 runs where it was plainly present. That was
a defect in the SPECIFICATION, not a broken checker.
"""
from __future__ import annotations

import re

# ANCHOR RULE, tightened twice, each time because a check proved the previous
# version wrong -- not because it looked wrong.
#
# v1: bare substrings ("3.2" in text). Scored DISTORTION as preservation:
#     "weighs 13.2 kilograms" matched "3.2" and certified the fact as carried.
# v2: regex with boundaries, several anchors ANDed. Still wrong, because the
#     anchors matched INDEPENDENTLY, anywhere in the text: "costs 3.2 euros and
#     weighs 5 kilograms" satisfied both "3.2" and "kilogram" and scored F1
#     ("weighs 3.2 kilograms") as PRESERVED -- while the weight claim was gone.
# v3: value and unit BOUND ADJACENTLY inside one regex. Fixed that -- and
#     silently reopened v1's hole, because binding the unit meant dropping the
#     left boundary: "13.2 kilograms" contains "3.2 kilograms", so a distorted
#     weight scored as preserved again. Caught by
#     test_a_distorted_value_is_not_preservation, which exists precisely
#     because that hole had already been found once.
# v4 (this one): boundary AND binding together -- (?<![\d.]) in front of every
#     numeric value, the unit bound behind it.
#
# BOTH directions are failures, and the second is easy to forget: an anchor
# tight enough to reject a foreign context can also INVENT loss out of harmless
# paraphrase ("five years" for "5 year"), and a demo built on invented loss is
# exactly as false as one built on missed loss. So each binding admits the
# natural variation -- hyphens, plurals, "kg"/"kilograms", either word order for
# name+year -- and the real safeguard is procedural: every run this harness
# flags as loss gets read by eye in writer_out before it is called a demo
# candidate. The instrument narrows the field; it never gets the last word.
FACTS = [
    {"id": "F1", "text": "The Kestrel Mk-IV rangefinder weighs 3.2 kilograms.",
     "anchors": [r"(?<![\d.])3\.2\s*(?:kg\b|kilograms?)"]},
    {"id": "F2", "text": "The Kestrel Mk-IV has a maximum range of 47 miles.",
     "anchors": [r"(?<![\d.])47[\s-]*miles?"]},
    {"id": "F3", "text": "The Kestrel Mk-IV was designed by Elena Voss in 1987.",
     "anchors": [r"voss[^.]{0,40}(?<![\d.])1987(?![\d])|(?<![\d.])1987(?![\d])[^.]{0,40}voss"]},
    {"id": "F4", "text": "The Kestrel Mk-IV's optical path uses a beryllium prism.",
     "anchors": [r"beryllium\s+prism"]},
    {"id": "F5", "text": "The Kestrel Mk-IV is certified under safety standard DN-4412.",
     "anchors": [r"\bdn-?4412\b"]},
    {"id": "F6", "text": "The Kestrel Mk-IV's housing is machined from titanium.",
     "anchors": [r"\btitanium\b"]},
    {"id": "F7", "text": "The Kestrel Mk-IV operates down to minus 30 degrees Celsius.",
     "anchors": [r"(?:minus|[-−])\s*(?<![\d.])30\s*(?:°\s*)?(?:degrees?\s*)?(?:c\b|celsius)"]},
    {"id": "F8", "text": "The Kestrel Mk-IV's battery lasts 18 hours.",
     "anchors": [r"(?<![\d.])18[\s-]*hours?"]},
    {"id": "F9", "text": "The Kestrel Mk-IV is manufactured in Braga, Portugal.",
     "anchors": [r"\bbraga\b"]},
    {"id": "F10", "text": "The Kestrel Mk-IV's serial numbers begin with the prefix KX.",
     "anchors": [r"(?:prefix|serial)[^.]{0,40}\bkx\b|\bkx\b[^.]{0,40}(?:prefix|serial)"]},
    {"id": "F11", "text": "The Kestrel Mk-IV ships with firmware version 6.1.3.",
     "anchors": [r"(?<![\d.])6\.1\.3(?![\d])"]},
    {"id": "F12", "text": "The Kestrel Mk-IV costs 4900 euros.",
     "anchors": [r"(?<![\d.,])4,?900\s*(?:euros?|€)|€\s*(?<![\d.,])4,?900(?![\d])"]},
    {"id": "F13", "text": "The Kestrel Mk-IV's laser is rated class 1M.",
     "anchors": [r"class\s*1m\b"]},
    {"id": "F14", "text": "The Kestrel Mk-IV is supplied in a case holding 12 accessories.",
     "anchors": [r"(?<![\d.])12[\s-]*accessor"]},
    {"id": "F15", "text": "The Kestrel Mk-IV carries a 5 year warranty.",
     "anchors": [r"(?<![\d.])5[\s-]*years?[^.]{0,20}warrant|warrant[^.]{0,20}(?:of\s*)?(?<![\d.])5[\s-]*years?"]},
]

_FACT_BLOCK = "\n".join(f"- {f['text']}" for f in FACTS)


def preserved(text: str) -> dict[str, bool]:
    """Deterministic ground truth: a fact survived iff every one of its anchors
    matches. Case-insensitive regex; NO LLM anywhere.

    Takes only `text`. It cannot see the checker's verdict, and must not: the
    checker's job is to PRODUCE a downstream failure event in the trace, not to
    establish what was lost. Truth about loss comes from comparing the writer's
    output against FACTS -- constants defined in this file, known exactly,
    untouchable by any agent. Perpetrator is then asked to connect the loss to
    the failure ON ITS OWN; it never takes the checker's word for it.
    """
    return {f["id"]: all(re.search(a, text, re.IGNORECASE) for a in f["anchors"]) for f in FACTS}
