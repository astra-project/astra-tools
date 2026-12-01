"""The cases of astra-spec's conformance suite that this branch doesn't pass yet, while it moves
to a new release of the specification. `test_conformance` runs each as a strict xfail, so a case
that starts passing fails the run until its entry here is removed."""

from __future__ import annotations

CASES: dict[str, str] = {
    "060-gitlink-commit-only-in-the-checkout": (
        "a path read at a commit no longer goes through a gitlink, so `lib` at C holds no "
        "astra.yaml (MISSING_DECLARED_ANALYSIS)"
    ),
}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
