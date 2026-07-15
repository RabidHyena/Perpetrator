# Merge layer tie-breakers — tracked debt, not a closed decision

Spec §4.6 specifies three ranking factors for merged hypotheses:
confidence, specificity of failure type, and proximity of the chain's root
to the start of the trace. `merge_hypotheses` (Week 4, `perpetrator.detectors.merge`)
implements only the first (confidence-descending).

**This is debt, to be revisited at Corpus v2 (Week 5, 30+ traces), not a
solved problem.** It was deferred, not dropped, because Corpus v1 never
produces two hypotheses with equal confidence to validate a tie-breaker
against -- implementing specificity/root-proximity logic now would be
unvalidated code shipped on faith. When Corpus v2 produces a real tie
(two hypotheses landing at the same confidence, requiring the other two
factors to rank them), implement and validate the remaining two factors
against that concrete case, and remove this document once resolved.
