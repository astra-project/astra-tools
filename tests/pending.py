"""The cases of astra-spec's conformance suite that this branch doesn't pass yet, while it moves
to a new release of the specification. `test_conformance` runs each as a strict xfail, so a case
that starts passing fails the run until its entry here is removed."""

from __future__ import annotations

_JUDGED = (
    "it expects DECLARED_ANALYSIS_INVALID, which astra-spec #131 removes: an analysis from a "
    "commit is no longer judged as its own root there"
)

_REQUIRED = (
    "it expects MISSING_REQUIRED_OPTION, which astra-spec #131 removes with the constraints "
    "between options"
)

_INCOMPATIBLE = (
    "it expects INCOMPATIBLE_OPTIONS, which astra-spec #131 removes with the constraints between "
    "options"
)

CASES: dict[str, str] = {
    "030-missing-required-option": _REQUIRED,
    "031-incompatible-options": _INCOMPATIBLE,
    "033-requirement-broken-through-inheritance": _REQUIRED,
    "058-declared-analysis-invalid-at-its-commit": _JUDGED,
    "060-gitlink-commit-only-in-the-checkout": (
        "a path read at a commit no longer goes through a gitlink, so `lib` at C holds no "
        "astra.yaml (MISSING_DECLARED_ANALYSIS)"
    ),
    "095-requires-names-an-unused-decision": _REQUIRED,
    "098-constraint-through-a-pin": _REQUIRED,
    "104-pinned-universe-leaves-its-own-decision-unset": _JUDGED,
    "129-declared-at-a-commit-with-no-analysis-at-the-top": (
        f"{_JUDGED}; and MISSING_TOP_ANALYSIS, which only that judgment checked on a folder "
        "declared at a commit, so the analysis is valid until a declaration with a commit names "
        "the top of a repository (MISSING_DECLARED_ANALYSIS)"
    ),
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
