"""The cases of astra-spec's conformance suite that this branch doesn't pass yet, while it moves
to a new release of the specification. `test_conformance` runs each as a strict xfail, so a case
that starts passing fails the run until its entry here is removed."""

from __future__ import annotations

_EVERY_DECISION = (
    "it expects MISSING_DECISION for a decision the universe leaves unset, which this branch "
    "reports only where it works out that the universe uses the decision: astra-spec #131 asks a "
    "universe to set every decision of the analysis and its sub-analyses (commit 16, `Validator: "
    "a universe sets every decision of the analysis`)"
)

CASES: dict[str, str] = {
    "044-missing-decision-through-a-sub-analysis": _EVERY_DECISION,
    "089-decision-no-output-lists-left-unset": _EVERY_DECISION,
    "139-sub-analysis-pins-a-universe-of-the-top": (
        "a sub-analysis pins a universe of the analysis at the top of its repository, which this "
        "branch looks for only in the sub-analysis's file and its element's analysis, and so "
        "reports UNKNOWN_PIN_UNIVERSE (commit 15, `Validator: a pin names a universe of the top "
        "of its element's repository`)"
    ),
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
