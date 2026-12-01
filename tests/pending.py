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

_UNUSED = (
    "it expects UNUSED_DECISION, which astra-spec #131 removes: #131 has no rule on unused "
    "decisions"
)

_INACTIVE = (
    "it expects INACTIVE_DECISION, which astra-spec #131 removes: #131 has no rule on unused "
    "decisions"
)

_REQUIRED_INACTIVE = (
    "it expects MISSING_REQUIRED_OPTION and INACTIVE_DECISION, which astra-spec #131 removes with "
    "the constraints between options and the rule on unused decisions"
)

CASES: dict[str, str] = {
    "030-missing-required-option": _REQUIRED,
    "031-incompatible-options": _INCOMPATIBLE,
    "033-requirement-broken-through-inheritance": _REQUIRED,
    "058-declared-analysis-invalid-at-its-commit": _JUDGED,
    "059-earlier-results-through-an-import": (
        "it reads `previous`'s `u1` through a universe import, which astra-spec #131 removes: "
        "`previous_u1` is now a universe that selects nothing and doesn't build `previous`, until "
        "a pin names a universe of the top of the repository its element is read from"
    ),
    "060-gitlink-commit-only-in-the-checkout": (
        "a path read at a commit no longer goes through a gitlink, so `lib` at C holds no "
        "astra.yaml (MISSING_DECLARED_ANALYSIS)"
    ),
    "069-decision-of-an-unbuilt-output-set": _INACTIVE,
    "088-unused-decision": _UNUSED,
    "090-case-on-an-excluded-option-uses-statically": _INACTIVE,
    "091-base-universe-key-used-by-derived-universes": _INACTIVE,
    "092-unused-key-through-a-chain": _UNUSED,
    "094-constraint-of-an-unused-decision-not-judged": _INACTIVE,
    "095-requires-names-an-unused-decision": _REQUIRED_INACTIVE,
    "096-incompatible-with-names-an-unused-decision": _INACTIVE,
    "098-constraint-through-a-pin": _REQUIRED_INACTIVE,
    "104-pinned-universe-leaves-its-own-decision-unset": _JUDGED,
    "113-branch-key-set-where-not-taken": _INACTIVE,
    "129-declared-at-a-commit-with-no-analysis-at-the-top": (
        f"{_JUDGED}; and MISSING_TOP_ANALYSIS, which only that judgment checked on a folder "
        "declared at a commit, so the analysis is valid until a declaration with a commit names "
        "the top of a repository (MISSING_DECLARED_ANALYSIS)"
    ),
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
