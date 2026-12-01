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
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
