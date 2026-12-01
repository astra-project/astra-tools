"""Requirements: which results of a resolved analysis a request requires.

A runner asks for some results (`requirements`), and each result of the analysis is then in
exactly one of three tuples: `required`, what was asked for and everything it reads; `optional`,
what the request leaves to the runner; and `not_required`, what is in a universe the request
doesn't name, or only a case a switch doesn't take leads to. Each tuple holds result ids, in the
order `ResolvedAnalysis.results` gives them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from astra.model import to_json


@dataclass(frozen=True)
class Requirements:
    """Each result of an analysis, by its id, as a request requires it."""

    required: tuple[str, ...]  # asked for, or read by one that is, transitively
    optional: tuple[str, ...]  # neither required nor not required
    not_required: tuple[str, ...]  # in a universe the request doesn't name, or off-branch

    def to_json(self) -> dict[str, Any]:
        """The requirements as JSON (`astra.model.to_json`)."""
        value: dict[str, Any] = to_json(self)
        return value
