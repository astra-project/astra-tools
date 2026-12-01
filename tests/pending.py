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

_KEY_THROUGH_COMMIT = (
    "it expects UNRESOLVED_ADDRESS for a universe key through a declaration with a `commit`, which "
    "this branch doesn't check yet (commit 14, `Validator: nothing lists, switches on or sets a "
    "decision through a commit`)"
)

CASES: dict[str, str] = {
    "020-input-in-results": (
        "it expects MISPLACED_INPUT for an input inside its analysis's `results/`, where this "
        "branch reports RESERVED_PATH (commit 12, `Validator: MISPLACED_INPUT`)"
    ),
    "044-missing-decision-through-a-sub-analysis": _EVERY_DECISION,
    "089-decision-no-output-lists-left-unset": _EVERY_DECISION,
    "098-unpinned-per-universe-read-through-a-commit": (
        "it expects UNRESOLVED_ADDRESS for an address without a pin, through a declaration with a "
        "`commit`, that names an output with a result per universe, which this branch doesn't "
        "check yet (commit 14, `Validator: nothing lists, switches on or sets a decision through "
        "a commit`)"
    ),
    "119-evidence-cites-a-switch": (
        "it expects UNRESOLVED_ADDRESS for an `artifact` that names a switch, which this branch "
        "still takes where each of its cases names an output (commit 14, `Validator: nothing "
        "lists, switches on or sets a decision through a commit`)"
    ),
    "127-no-analysis-at-the-top": (
        "it validates a folder below the top, where this branch raises NoAnalysisError for a "
        "folder with no astra.yaml instead of judging the analysis at the top (commit 10, "
        "`Validator: the analysis is the one at the top of the repository`)"
    ),
    "129-sub-folder-declared-at-a-commit": (
        "it expects MISSING_DECLARED_ANALYSIS for a declaration with a `commit` whose `path` "
        "names a folder below the top of a repository, which this branch still follows (commit "
        "11, `Validator: a declaration with a commit names the top of a repository, and a path "
        "stays in its own`)"
    ),
    "132-key-through-a-remote": _KEY_THROUGH_COMMIT,
    "133-key-through-an-earlier-commit": _KEY_THROUGH_COMMIT,
    "134-key-through-a-sub-analysis-to-its-remote": _KEY_THROUGH_COMMIT,
    "137-declared-folder-is-another-repository": (
        "it expects DECLARATION_OUTSIDE_REPOSITORY for a declared folder that is the top of "
        "another repository, which this branch still follows (commit 11, `Validator: a "
        "declaration with a commit names the top of a repository, and a path stays in its own`)"
    ),
    "139-sub-analysis-pins-a-universe-of-the-top": (
        "a sub-analysis pins a universe of the analysis at the top of its repository, which this "
        "branch looks for only in the sub-analysis's file and its element's analysis, and so "
        "reports UNKNOWN_PIN_UNIVERSE (commit 15, `Validator: a pin names a universe of the top "
        "of its element's repository`)"
    ),
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
