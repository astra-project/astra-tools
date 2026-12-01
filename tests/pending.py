"""The cases of astra-spec's conformance suite that this branch doesn't pass yet, while it moves
to a new release of the specification. `test_conformance` runs each as a strict xfail, so a case
that starts passing fails the run until its entry here is removed."""

from __future__ import annotations

CASES: dict[str, str] = {}
"""Each pending case, by the name of its folder in `conformance/analyses/`, with the reason it
doesn't pass yet."""
