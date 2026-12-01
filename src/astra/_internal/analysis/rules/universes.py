"""Universes: a sub-analysis has no `universes` (`UNIVERSES_IN_SUB_ANALYSIS`); a universe's
`derived_from` names another of its analysis's universes (`UNKNOWN_DERIVED_FROM`) and its chain
doesn't loop (`DERIVED_FROM_CYCLE`); no two keys of its own `decisions` name one decision
(`DUPLICATE_ELEMENT`); its effective selection selects no excluded option
(`EXCLUDED_OPTION_SELECTED`); and a universe of the analysis at the top of a repository sets
every decision of that analysis and its sub-analyses (`MISSING_DECISION`).

A sub-analysis is an analysis in a folder below the top of its repository: one whose identity's
folder isn't "". Each entry of its `universes` breaks the first rule, reported at that entry,
whether the sub-analysis is validated as the root, driven or not, or read at a commit.

Every universe of every analysis of the stack is checked, on its own `decisions` and on its
effective selection (`universes.selections`). The last two rules aren't checked for a universe
that has no effective selection, and no rule is checked on a key that names nothing.
`MISSING_DECISION` is checked on each universe of a top, one read at a commit included, for every
decision of the top and of each analysis with a valid file that it reaches through declarations
without a `commit`. It spells each by its shortest address from the top, among equals the first
in alphabetical order.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, Resolution, Stack
from astra._internal.analysis.universes import Selection, names_option, options
from astra._internal.documents import document
from astra._internal.sources import paths
from astra.model.diagnostic import Diagnostic, Location

CODES = frozenset(
    {
        "UNIVERSES_IN_SUB_ANALYSIS",
        "UNKNOWN_DERIVED_FROM",
        "DERIVED_FROM_CYCLE",
        "DUPLICATE_ELEMENT",
        "EXCLUDED_OPTION_SELECTED",
        "MISSING_DECISION",
    }
)


def check(context: Context) -> Iterator[Diagnostic]:
    yield from _in_sub_analysis(context)
    for member, analysis in context.stack.determined():
        for id_, written in analysis.universes.items():
            if written.derived_from is not None:
                at = context.at(member.identity, ("universes", id_, "derived_from"))
                yield from _derived_from(context, analysis, id_, written.derived_from, at)
            universe = Element(member.identity, "universe", id_)
            yield from _duplicates(context, context.written[universe])
    for selection in context.selections.values():
        if selection is not None:
            for entry in selection.entries:
                if names_option(context.stack, entry):
                    yield from _selected(context, selection, entry)
    for member, analysis in context.stack.determined():
        if not member.identity.folder:
            yield from _missing(context, member.identity, analysis)


def _in_sub_analysis(context: Context) -> Iterator[Diagnostic]:
    """`UNIVERSES_IN_SUB_ANALYSIS` at each entry of a sub-analysis's `universes`. The message
    names the top of its repository as a path from its folder."""
    for member, analysis in context.stack.determined():
        identity = member.identity
        if not identity.folder:
            continue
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


def _derived_from(
    context: Context, analysis: document.Analysis, id_: str, named: str, at: Location
) -> Iterator[Diagnostic]:
    if named not in analysis.universes:
        message = f"`{id_}` derives from `{named}`, which isn't a universe of this analysis"
        yield context.diagnostic("UNKNOWN_DERIVED_FROM", message, at)
    else:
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


def _selected(context: Context, selection: Selection, entry: Resolution) -> Iterator[Diagnostic]:
    """`EXCLUDED_OPTION_SELECTED` on one selection of an effective selection."""
    decision, option = entry.element, entry.option
    assert decision is not None and option is not None
    universe = selection.universe.id
    selects = f"`{universe}` selects `{entry.key}: {option}`"
    if not selection.own(entry):
        assert entry.owner is not None  # the universe whose own `decisions` set it
        selects = f"`{universe}` inherits `{entry.key}: {option}` from `{entry.owner.id}`"
    at, related = _at(context, selection, entry)
    reason = options(context.stack, decision)[option].excluded
    if reason is not None:
        message = f"{selects}, which is excluded: {reason}"
        yield context.diagnostic("EXCLUDED_OPTION_SELECTED", message, at, related)


def _at(
    context: Context, selection: Selection, entry: Resolution
) -> tuple[Location, list[Location]]:
    """Where a rule broken by a selection is reported, and the places related: at its key, where
    the universe sets it itself; or at the universe's `derived_from`, with the key where it is
    written beside it, where the universe inherits it."""
    written = context.at(entry.file, entry.pointer, entry.key)
    if selection.own(entry):
        return written, []
    universe = selection.universe
    return context.at(universe.analysis, ("universes", universe.id, "derived_from")), [written]


def _duplicates(context: Context, own: tuple[Resolution, ...]) -> Iterator[Diagnostic]:
    """`DUPLICATE_ELEMENT` at each key of a universe's own `decisions` that names the decision an
    earlier one names, which is related."""
    first: dict[Element, Resolution] = {}
    for key in own:
        if key.element is None:
            continue
        other = first.setdefault(key.element, key)
        if other is not key:
            message = f"`{key.key}` and `{other.key}` name one decision: remove one"
            location = context.at(key.file, key.pointer, key.key)
            related = context.at(other.file, other.pointer, other.key)
            yield context.diagnostic("DUPLICATE_ELEMENT", message, location, [related])


def _missing(context: Context, top: Identity, analysis: document.Analysis) -> Iterator[Diagnostic]:
    """`MISSING_DECISION` for each decision that a universe of `top`, the analysis at the top of
    a repository, with an effective selection, leaves unset, of `top` and each analysis it
    reaches through declarations without a `commit` (`_addresses`): at the universe's
    `decisions`, or at the universe where it has none."""
    decisions = [
        (Element(identity, "decision", id_), ".".join((*chain, id_)))
        for identity, chain in _addresses(context.stack, top).items()
        for id_ in context.stack.analysis(identity).decisions
    ]
    for id_, universe in analysis.universes.items():
        selection = context.selections[Element(top, "universe", id_)]
        if selection is None:
            continue
        pointer = ("universes", id_, "decisions") if universe.decisions else ("universes", id_)
        location = context.at(top, pointer)
        for decision, address in decisions:
            if not selection.options(decision):
                message = f"`{id_}` selects nothing for `{address}`: select one of its options"
                yield context.diagnostic("MISSING_DECISION", message, location)


def _addresses(stack: Stack, top: Identity) -> dict[Identity, tuple[str, ...]]:
    """Each analysis whose file is valid that `top` reaches through declarations without a
    `commit`, with the ids of the shortest chain of them that reaches it, among equals the first
    in alphabetical order; () for `top`. In that order."""
    chains: dict[Identity, tuple[str, ...]] = {top: ()}
    reached = [top]
    while reached:
        found: dict[Identity, tuple[str, ...]] = {}
        for owner in reached:
            for id_, declaration in stack.analyses[owner].declarations.items():
                target, chain = declaration.reached, (*chains[owner], id_)
                if declaration.outcome != "reached" or declaration.declared.commit is not None:
                    continue
                assert target is not None  # a declaration that reached a valid file
                if target not in chains and (target not in found or chain < found[target]):
                    found[target] = chain
        chains |= found
        reached = list(found)
    return dict(sorted(chains.items(), key=lambda item: (len(item[1]), item[1])))
