"""The validator rules, in a module for each subject: names, folders, inputs, and so on.

A rule module has `CODES`, the codes it reports, and `check(context)`, the diagnostics it
finds in a `Context`. It plugs in by being listed in `MODULES`. `validate()` lists every
validator code of `rules.json` that no module declares as `unchecked`.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from astra._internal.analysis.rules import (
    collisions,
    commits,
    decisions,
    declarations,
    folders,
    inputs,
    insights,
    names,
    outputs,
    pins,
    recipes,
    selections,
    universes,
)
from astra._internal.analysis.rules.context import Context
from astra.model.diagnostic import Diagnostic


class RuleModule(Protocol):
    CODES: frozenset[str]

    def check(self, context: Context) -> Iterable[Diagnostic]: ...


MODULES: tuple[RuleModule, ...] = (
    names,
    folders,
    collisions,
    inputs,
    decisions,
    outputs,
    recipes,
    universes,
    pins,
    insights,
    declarations,
    selections,
    commits,
)

CODES = frozenset(code for module in MODULES for code in module.CODES)
"""The validator codes the rules report."""


def check(context: Context) -> list[Diagnostic]:
    """Every diagnostic of every rule module. A `MUST` this pass finds in the files of an
    analysis from a commit, which isn't among those it breaks judged on its own there, has the
    places that lead to its tree as related places (`commits.related`)."""
    judged = list(commits.check(context))
    found = [d for module in MODULES if module is not commits for d in module.check(context)]
    return [*commits.related(context, found, set(judged)), *judged]
