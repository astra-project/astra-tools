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

_CLASHING = (
    "it expects CLASHING_RESULT_NAME, which astra-spec #131 removes: each result has its place "
    "beside its recipe"
)

_LOOPING = "it expects LOOPING_KEY, which astra-spec #131 removes with driving"

_NOT_BUILT = "it expects NOT_BUILT_IN_UNIVERSE, which astra-spec #131 removes with driving"

_UNDRIVEN = "it expects UNDRIVEN_DECLARATION, which astra-spec #131 removes with driving"

_BOTH = (
    "it expects NOT_BUILT_IN_UNIVERSE and UNDRIVEN_DECLARATION, which astra-spec #131 removes with "
    "driving"
)

_TWO_PLACES = (
    "it expects RESULT_IN_TWO_PLACES, which astra-spec #131 removes with driving: each result has "
    "one place, beside its recipe"
)

_THROUGH_COMMIT = (
    "it expects KEY_THROUGH_COMMIT, which astra-spec #131 removes: there, a key through a "
    "declaration with a `commit` breaks UNRESOLVED_ADDRESS, which this branch doesn't check yet"
)

CASES: dict[str, str] = {
    "030-missing-required-option": _REQUIRED,
    "031-incompatible-options": _INCOMPATIBLE,
    "033-requirement-broken-through-inheritance": _REQUIRED,
    "041-output-and-declaration-share-an-id": _CLASHING,
    "044-not-built-in-universe": _NOT_BUILT,
    "046-looping-key": _LOOPING,
    "050-undriven-declaration": _UNDRIVEN,
    "056-result-in-two-places": _TWO_PLACES,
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
    "083-switch-and-declaration-share-an-id": _CLASHING,
    "088-unused-decision": _UNUSED,
    "090-case-on-an-excluded-option-uses-statically": _INACTIVE,
    "091-base-universe-key-used-by-derived-universes": _INACTIVE,
    "092-unused-key-through-a-chain": _UNUSED,
    "094-constraint-of-an-unused-decision-not-judged": _INACTIVE,
    "095-requires-names-an-unused-decision": _REQUIRED_INACTIVE,
    "096-incompatible-with-names-an-unused-decision": _INACTIVE,
    "098-constraint-through-a-pin": _REQUIRED_INACTIVE,
    "104-pinned-universe-leaves-its-own-decision-unset": _JUDGED,
    "107-analysis-whose-decision-is-used-needs-a-key": _BOTH,
    "108-switch-on-an-undriven-decision": _BOTH,
    "109-declared-switch-read-through-an-undriven-chain": _BOTH,
    "111-declared-switch-on-an-undriven-decision": _NOT_BUILT,
    "113-branch-key-set-where-not-taken": _INACTIVE,
    "114-case-taken-through-an-undriven-declaration": _BOTH,
    "116-driving-determined-by-one-universe": _BOTH,
    "118-root-without-universes-reaches-through-its-pin": _BOTH,
    "123-unpinned-evidence-cites-an-undriven-switch": _BOTH,
    "129-declared-at-a-commit-with-no-analysis-at-the-top": (
        f"{_JUDGED}; and MISSING_TOP_ANALYSIS, which only that judgment checked on a folder "
        "declared at a commit, so the analysis is valid until a declaration with a commit names "
        "the top of a repository (MISSING_DECLARED_ANALYSIS)"
    ),
    "132-key-through-a-remote": _THROUGH_COMMIT,
    "133-key-through-a-folder-at-a-commit": _THROUGH_COMMIT,
    "134-key-through-a-sub-analysis-to-its-remote": _THROUGH_COMMIT,
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
