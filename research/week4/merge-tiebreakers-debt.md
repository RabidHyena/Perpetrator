# Merge layer tie-breakers — tracked debt, not a closed decision

**Update (Task 11 revisit, post-Task 10 D2 redefinition): `merge_hypotheses` no
longer returns one flat confidence-ranked list.** It returns a `MergeResult`
with `loop_findings` (ranked) and `corruption_candidates` (an unranked set).
This document's ranking discussion below applies to `loop_findings` only --
D2's confidence was proven (Task 10, five falsified discriminators,
PERPETRATOR_SPEC.md 4.5) not to order corruption candidates by causal
likelihood, so `corruption_candidates` was deliberately taken out of any
cross-type or intra-type ranking rather than left in a sort that implied a
hierarchy the data doesn't support. See PERPETRATOR_SPEC.md 4.6.

Spec §4.6 specifies three ranking factors for merged hypotheses:
confidence, specificity of failure type, and proximity of the chain's root
to the start of the trace. `merge_hypotheses` (Week 4, `perpetrator.detectors.merge`)
implements only the first (confidence-descending), and only for `loop_findings`.

**This is debt, to be revisited at Corpus v2 (Week 5, 30+ traces), not a
solved problem.** It was deferred, not dropped, because Corpus v1 never
produces two hypotheses with equal confidence to validate a tie-breaker
against -- implementing specificity/root-proximity logic now would be
unvalidated code shipped on faith. When Corpus v2 produces a real tie
(two hypotheses landing at the same confidence, requiring the other two
factors to rank them), implement and validate the remaining two factors
against that concrete case, and remove this document once resolved.

**A distinct issue, found on final whole-branch review: the clustering
itself is order-dependent and non-transitive, separately from the
tie-breaker gap above.** `merge_hypotheses` pops one hypothesis at a time
and groups everything within `jaccard_threshold` of THAT ONE hypothesis
against the (still-unmerged) remainder -- it never re-checks pairwise
similarity across the growing group. So if hypothesis A overlaps B, and B
overlaps C, but A does not overlap C directly, the result depends on
input order: whichever of A/C is popped first "claims" B into its group,
and the other stands alone, even though a transitive reading of the same
Jaccard threshold would put all three together. This is not the same gap
as the missing specificity/root-proximity ranking factors -- it's a
correctness property of the grouping step that runs before ranking even
applies. When Corpus v2 produces a real tie that motivates implementing
the tie-breaker factors above, the clustering should ALSO be made
transitive at the same time, e.g. via connected-components over the
Jaccard-similarity graph -- the same pattern
`perpetrator.detectors.loop._cluster_node_visits` already uses to solve
exactly this kind of grouping problem (there, nodes are node-visits and
edges are core-similarity above threshold; here nodes would be
hypotheses and edges would be Jaccard-similarity above threshold, with
`_merge_group` applied per connected component instead of per
greedily-popped group). Not fixed here -- Corpus v1 has no real tie to
validate a transitive-clustering change against yet.
