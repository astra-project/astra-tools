"""The rules on selections: a universe's own `decisions` give each decision one key
(`DUPLICATE_ELEMENT`); every universe sets every decision it uses, of its analysis and of each
analysis its analysis's universes drive (`MISSING_DECISION`); and every pin names a universe
(`UNKNOWN_PIN_UNIVERSE`).

Every universe of every analysis of the stack is checked, a driven analysis's own included,
with its own analysis driving (Results *uses*). A universe with no effective selection is
checked by `DUPLICATE_ELEMENT` on its own `decisions`, and not by `MISSING_DECISION`, which isn't
checked either for a decision of an undetermined analysis, for one whose use is undetermined,
nor through a chain whose driving is. A key or a reference that names nothing is checked by
none. A key through a declaration with a `commit` still drives, but an analysis that only such
keys drive, which the specification drives through no such declaration, isn't checked by
`MISSING_DECISION`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, Resolution
from astra._internal.analysis.universes import Chain, Selection, built
from astra._internal.documents import document
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"DUPLICATE_ELEMENT", "MISSING_DECISION", "UNKNOWN_PIN_UNIVERSE"})


def check(context: Context) -> Iterator[Diagnostic]:
    for member, analysis in context.stack.determined():
        building = built(context.driven[member.identity], member.identity)
        for id_, universe in analysis.universes.items():
            element = Element(member.identity, "universe", id_)
            own = context.written[element]
            selection = context.selections[element]
            yield from _duplicates(context, own, () if selection is None else selection.inherited)
            if selection is not None:
                yield from _missing(context, selection, universe, building)
    yield from _pins(context)


def _from_commit(chain: Chain) -> Chain | None:
    """`chain` up to its first declaration with a `commit`; None where it has none."""
    end = next((i for i, d in enumerate(chain, 1) if d.declared.commit is not None), None)
    return None if end is None else chain[:end]


def _duplicates(
    context: Context, own: tuple[Resolution, ...], inherited: tuple[Resolution, ...]
) -> Iterator[Diagnostic]:
    """Each own key that spells a decision the universe inherits under another key, or that an
    earlier key of its own spells: the inherited keys, or else the first own one, stand."""
    inherited_keys = {entry.key for entry in inherited}
    standing: dict[Element, Resolution] = {}
    for entry in reversed(inherited):
        if entry.element is not None:
            standing[entry.element] = entry
    for key in own:
        if key.element is None:
            continue
        other = standing.setdefault(key.element, key)
        if other is key or key.key in inherited_keys:
            continue
        if other.key in inherited_keys:
            message = (
                f"`{key.key}` spells the decision this universe inherits as `{other.key}`: set "
                f"it under `{other.key}`, and remove `{key.key}`"
            )
        else:
            message = (
                f"`{key.key}` and `{other.key}` spell one decision, which a universe sets under "
                "one key: remove one or the other"
            )
        location = context.at(key.file, key.pointer, key.key)
        related = context.at(other.file, other.pointer, other.key)
        yield context.diagnostic("DUPLICATE_ELEMENT", message, location, [related])


def _missing(
    context: Context,
    selection: Selection,
    universe: document.Universe,
    building: Mapping[Identity, tuple[Chain, ...]],
) -> Iterator[Diagnostic]:
    """Each decision the universe uses that its effective selection leaves unset, of the
    universe's analysis and of each analysis its analysis's universes drive (Results *uses*),
    spelled through the first chain that reaches it through no declaration with a `commit`. An
    analysis that only chains through such a declaration reach is only read, never driven: none
    of its decisions is missing."""
    name = selection.universe
    used = context.used(name)
    pointer = ("universes", name.id, "decisions") if universe.decisions else ("universes", name.id)
    location = context.at(name.analysis, pointer)
    for identity, chains in building.items():
        chain = next((chain for chain in chains if _from_commit(chain) is None), None)
        if chain is None:
            continue
        for id_ in context.stack.analysis(identity).decisions:
            decision = Element(identity, "decision", id_)
            if decision not in used or selection.options(decision):
                continue
            spelled = ".".join((*(declaration.id for declaration in chain), id_))
            message = f"`{name.id}` selects nothing for `{spelled}`, which it uses"
            if chain:
                through = ".".join(declaration.id for declaration in chain)
                message += (
                    f": this analysis's universes drive `{through}`, so each of them sets the "
                    "decisions of it that it uses"
                )
            yield context.diagnostic("MISSING_DECISION", message, location)


def _pins(context: Context) -> Iterator[Diagnostic]:
    """Each pin whose file has no entry with its id, where the analysis whose element its
    reference names has no universe with that id either."""
    stack = context.stack
    for resolution in stack.resolutions:
        pin, element = resolution.pin, resolution.element
        if pin is None or element is None:  # no pin, or its reference names nothing
            continue
        if context.pins[resolution] is not None:
            continue
        detail = f"this file's `universes` has no entry `{pin}`"
        if element.analysis != resolution.file:
            through = ".".join(resolution.address.declarations)
            detail += f", nor has `{through}` a universe `{pin}`"
        message = f"the pin `#{pin}` of `{resolution.written}` names no universe: {detail}"
        location = context.at(resolution.file, resolution.pointer)
        yield context.diagnostic("UNKNOWN_PIN_UNIVERSE", message, location)
