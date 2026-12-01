"""Universes: a sub-analysis has no `universes` (`UNIVERSES_IN_SUB_ANALYSIS`); a universe's
`derived_from` names another of its analysis's universes (`UNKNOWN_DERIVED_FROM`) and its chain
doesn't loop (`DERIVED_FROM_CYCLE`); no two keys of a universe's own `decisions` name one
decision (`DUPLICATE_ELEMENT`); and each universe sets every decision of its analysis and of its
sub-analyses (`MISSING_DECISION`), and selects no excluded option (`EXCLUDED_OPTION_SELECTED`).

A sub-analysis is an `astra.yaml` of the stack in a folder below the top of its repository: one
whose identity's folder isn't "". Each entry of its `universes` breaks the first rule, and is
judged by no other. The universes of every analysis at the top of a repository of the stack are
checked, in the working tree or at a commit, on their selections (`universes.selections`). None
of the last two is checked for a universe that has no selections, nor for a decision of a file
that isn't a valid document, and no selection that names nothing is checked.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, Resolution
from astra._internal.analysis.universes import Selection, names_option, options, parts
from astra._internal.documents import document
from astra._internal.sources import paths
from astra.model.diagnostic import Diagnostic, Location

CODES = frozenset(
    {
        "UNIVERSES_IN_SUB_ANALYSIS",
        "UNKNOWN_DERIVED_FROM",
        "DERIVED_FROM_CYCLE",
        "DUPLICATE_ELEMENT",
        "MISSING_DECISION",
        "EXCLUDED_OPTION_SELECTED",
    }
)


def check(context: Context) -> Iterator[Diagnostic]:
    for member, analysis in context.stack.determined():
        identity = member.identity
        if identity.folder:
            yield from _in_sub_analysis(context, identity, analysis)
            continue
        spelled = _spelled(context, identity)
        for id_, written in analysis.universes.items():
            universe = Element(identity, "universe", id_)
            if written.derived_from is not None:
                at = context.at(identity, ("universes", id_, "derived_from"))
                yield from _derived_from(context, analysis, id_, written.derived_from, at)
            yield from _duplicates(context, context.written[universe])
            selection = context.selections[universe]
            if selection is None:
                continue
            yield from _missing(context, selection, written, spelled)
            for entry in selection.entries:
                if names_option(context.stack, entry):
                    yield from _excluded(context, selection, entry)


def _in_sub_analysis(
    context: Context, identity: Identity, analysis: document.Analysis
) -> Iterator[Diagnostic]:
    """`UNIVERSES_IN_SUB_ANALYSIS` at each entry of a sub-analysis's `universes`. The message
    names the top of its repository as a path from its folder."""
    top = paths.to_top(identity.folder)
    for id_ in analysis.universes:
        message = (
            f"`{id_}` is in the `universes` of a sub-analysis, which has none: the analysis at "
            f"the top of its repository, `{top}` from its folder, sets its decisions. Move "
            f"`{id_}` there; an analysis that needs universes of its own goes in its own "
            "repository, declared by `url` and `commit`"
        )
        at = context.at(identity, ("universes",), id_)
        yield context.diagnostic("UNIVERSES_IN_SUB_ANALYSIS", message, at)


def _spelled(context: Context, top: Identity) -> dict[Identity, str]:
    """The analysis `top` and each of its sub-analyses, by the shortest address of declarations
    with no `commit` that reaches it from `top`, among equals the first in alphabetical order:
    "" for `top`, then `stage`, `stage.inner`."""
    found = {top: ""}
    reached = [top]
    while reached:
        more: dict[Identity, str] = {}
        for owner in reached:
            for id_, declaration in context.stack.analyses[owner].declarations.items():
                target = declaration.reached
                if target is None or declaration.declared.commit is not None or target in found:
                    continue
                spelled = ".".join(filter(None, (found[owner], id_)))
                if target not in more or spelled < more[target]:
                    more[target] = spelled
        found |= more
        reached = list(more)
    return found


def _missing(
    context: Context, selection: Selection, written: document.Universe, spelled: dict[Identity, str]
) -> Iterator[Diagnostic]:
    """Each decision of the universe's analysis and of its sub-analyses that its selections
    leave unset."""
    universe = selection.universe
    pointer = (
        ("universes", universe.id, "decisions") if written.decisions else ("universes", universe.id)
    )
    location = context.at(universe.analysis, pointer)
    for member in parts(context.stack, universe.analysis):
        if member.analysis is None:
            continue
        for id_ in member.analysis.decisions:
            decision = Element(member.identity, "decision", id_)
            if selection.options(decision):
                continue
            prefix = spelled.get(member.identity, member.identity.folder)
            address = ".".join(filter(None, (prefix, id_)))
            message = (
                f"`{universe.id}` selects nothing for `{address}`: a universe sets every decision "
                "of the analysis and of its sub-analyses"
            )
            yield context.diagnostic("MISSING_DECISION", message, location)


def _duplicates(context: Context, own: tuple[Resolution, ...]) -> Iterator[Diagnostic]:
    """Each own key that spells a decision an earlier key of its own spells: the first stands."""
    standing: dict[Element, Resolution] = {}
    for key in own:
        if key.element is None:
            continue
        other = standing.setdefault(key.element, key)
        if other is key:
            continue
        message = (
            f"`{key.key}` and `{other.key}` spell one decision, which a universe sets under one "
            "key: remove one or the other"
        )
        location = context.at(key.file, key.pointer, key.key)
        related = context.at(other.file, other.pointer, other.key)
        yield context.diagnostic("DUPLICATE_ELEMENT", message, location, [related])


def _derived_from(
    context: Context, analysis: document.Analysis, id_: str, named: str, at: Location
) -> Iterator[Diagnostic]:
    if named not in analysis.universes:
        message = f"`{id_}` derives from `{named}`, which isn't a universe of this analysis"
        yield context.diagnostic("UNKNOWN_DERIVED_FROM", message, at)
        return
    loop = _loop(analysis, id_)
    if loop is not None:
        message = (
            f"`{id_}`'s chain of `derived_from` loops ({' → '.join(loop)}): give one "
            "universe on the loop its whole selection, without `derived_from`"
        )
        yield context.diagnostic("DERIVED_FROM_CYCLE", message, at)


def _loop(analysis: document.Analysis, id_: str) -> tuple[str, ...] | None:
    """The chain of `derived_from` from `id_` back to it, where `id_` is on a loop; None where
    it isn't, though its chain may reach one: only a universe on the loop breaks
    DERIVED_FROM_CYCLE."""
    chain = [id_]
    while True:
        named = analysis.universes[chain[-1]].derived_from
        if named is None or named not in analysis.universes:
            return None
        if named == id_:
            return (*chain, named)
        if named in chain:
            return None
        chain.append(named)


def _excluded(context: Context, selection: Selection, entry: Resolution) -> Iterator[Diagnostic]:
    """`EXCLUDED_OPTION_SELECTED` where `entry`, one of a universe's selections, selects an
    excluded option: at its key, where the universe sets it itself; or at the universe's
    `derived_from`, with the key where it is written beside it, where the universe takes it."""
    decision, option = entry.element, entry.option
    assert decision is not None and option is not None
    reason = options(context.stack, decision)[option].excluded
    if reason is None:
        return
    universe = selection.universe
    written = context.at(entry.file, entry.pointer, entry.key)
    if selection.own(entry):
        selects, at, related = f"`{universe.id}` selects `{entry.key}: {option}`", written, []
    else:
        assert entry.owner is not None  # the universe whose own `decisions` set it
        selects = f"`{universe.id}` takes `{entry.key}: {option}` from `{entry.owner.id}`"
        at = context.at(universe.analysis, ("universes", universe.id, "derived_from"))
        related = [written]
    message = f"{selects}, which is excluded: {reason}"
    yield context.diagnostic("EXCLUDED_OPTION_SELECTED", message, at, related)
