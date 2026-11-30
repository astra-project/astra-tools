"""The rules on what a universe selects, and on the universe a thing is read in. On selections:
a universe's own `decisions` give each decision one key (`DUPLICATE_ELEMENT`); no key leaves its
repository and revision, through a `commit`, a `url` or a gitlink (`KEY_THROUGH_COMMIT`), as
what is read at a commit selects its own decisions; every universe sets every decision it uses
(`MISSING_DECISION`); and every pin names a universe (`UNKNOWN_PIN_UNIVERSE`).

The universes are those of the root of each repository the stack reads in, each judged from
its own root (Results *uses*). A universe with no effective selection is checked by the first
two on its own `decisions`, and not by `MISSING_DECISION`, which isn't checked either for a
decision whose use is undetermined. A key or a reference that names nothing is checked by none,
but for `KEY_THROUGH_COMMIT`, judged on its hops as far as they lead.

On the universe a thing is read in: an output built per universe, a switch or a decision is
used only in a universe of its own repository and revision (`NOT_BUILT_IN_UNIVERSE`). That holds
over what the stack's root reaches (`universes.run`), in each universe it reaches something in,
built there or not, through the case each switch takes, and at a switch's own `switch` even
where it is undetermined; but not in a universe with no effective selection. It is reported
where the two meet: at the address that reads another repository's output or switch in a
universe of its own, or that pins one of its own to another's universe, and not again at what
that one reads or lists there in turn. Constraints use nothing.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Hop, Resolution
from astra._internal.analysis.universes import Selection, local, own_universes
from astra.model.diagnostic import Diagnostic

CODES = frozenset(
    {
        "DUPLICATE_ELEMENT",
        "KEY_THROUGH_COMMIT",
        "MISSING_DECISION",
        "UNKNOWN_PIN_UNIVERSE",
        "NOT_BUILT_IN_UNIVERSE",
    }
)


def check(context: Context) -> Iterator[Diagnostic]:
    for root in context.stack.roots():
        for universe in own_universes(context.stack, root):
            own = context.written[universe]
            yield from _through_commit(context, own)
            yield from _duplicates(context, own)
            selection = context.selections[universe]
            if selection is not None:
                yield from _missing(context, selection)
    yield from _pins(context)
    yield from _not_built(context)


def read_only(hops: tuple[Hop, ...]) -> str | None:
    """How the first of `hops` that leaves its tree is read at a commit, as a message says it;
    None where none does."""
    for index, hop in enumerate(hops):
        if not hop.snapshot:
            continue
        spelled = ".".join(each.id for each in hops[: index + 1])
        declared = None if hop.declaration is None else hop.declaration.declared
        if declared is not None and declared.url is not None:
            how = "declared by `url` and `commit`"
        elif declared is not None and declared.commit is not None:
            how = "declared with a `commit`"
        else:
            how = "a submodule, read at the commit its gitlink records"
        return f"`{spelled}`, {how}"
    return None


def _through_commit(context: Context, own: tuple[Resolution, ...]) -> Iterator[Diagnostic]:
    """`KEY_THROUGH_COMMIT` at each key that, as far as it leads, leaves its tree."""
    for key in own:
        through = read_only(key.hops)
        if through is None:
            continue
        message = (
            f"`{key.key}` goes through {through}: a repository read at a commit selects its own "
            "decisions. Remove the key, and read its results pinned to one of its own universes"
        )
        location = context.at(key.file, key.pointer, key.key)
        yield context.diagnostic("KEY_THROUGH_COMMIT", message, location)


def _duplicates(context: Context, own: tuple[Resolution, ...]) -> Iterator[Diagnostic]:
    """Each own key that names a decision an earlier key of its universe names: the first
    stands."""
    standing: dict[Element, Resolution] = {}
    for key in own:
        if key.element is None:
            continue
        other = standing.setdefault(key.element, key)
        if other is key:
            continue
        message = (
            f"`{key.key}` and `{other.key}` name one decision, `{context.spelled(key.element)}` "
            "from the root, which a universe sets under one key: remove one or the other"
        )
        location = context.at(key.file, key.pointer, key.key)
        related = context.at(other.file, other.pointer, other.key)
        yield context.diagnostic("DUPLICATE_ELEMENT", message, location, [related])


def _missing(context: Context, selection: Selection) -> Iterator[Diagnostic]:
    """Each decision the universe uses that its effective selection leaves unset, by its
    address from the root: folder by folder, each file's in its order."""
    stack, name = context.stack, selection.universe
    used = context.used(name)
    written = stack.analysis(name.analysis).universes[name.id]
    pointer = ("universes", name.id, "decisions") if written.decisions else ("universes", name.id)
    location = context.at(name.analysis, pointer)
    for identity in sorted({decision.analysis for decision in used}, key=str):
        for id_ in stack.analysis(identity).decisions:
            decision = Element(identity, "decision", id_)
            if decision in used and not selection.options(decision):
                message = (
                    f"`{name.id}` selects nothing for `{context.spelled(decision)}`, which it uses"
                )
                yield context.diagnostic("MISSING_DECISION", message, location)


def _pins(context: Context) -> Iterator[Diagnostic]:
    """Each pin whose id names no entry of the `universes` at the root of its file's
    repository, where the root of the repository that supplies the element its reference names
    has no universe of that id either."""
    stack = context.stack
    for resolution in stack.resolutions:
        pin, element = resolution.pin, resolution.element
        if pin is None or element is None:  # no pin, or its reference names nothing
            continue
        entries = stack.universes(resolution.file.commit)
        if entries is None or pin in entries or context.pins[resolution] is not None:
            continue
        detail = f"the root of this repository has no entry `{pin}` in its `universes`"
        if element.analysis.commit != resolution.file.commit:
            through = ".".join(resolution.address.analysis)
            theirs = stack.universes(element.analysis.commit)
            if theirs is None:
                continue  # undetermined: its root's file isn't a valid document
            detail += (
                f", and `{pin}` is an import at the root of `{through}`'s repository, not one "
                "of its universes"
                if pin in theirs
                else f", nor has the root of `{through}`'s repository a universe `{pin}`"
            )
        message = f"the pin `#{pin}` of `{resolution.written}` names no universe: {detail}"
        location = context.at(resolution.file, resolution.pointer)
        yield context.diagnostic("UNKNOWN_PIN_UNIVERSE", message, location)


# --- the universe a thing is read in ---


def _used(entry: Resolution) -> str:
    """How an address uses its element, as a message says it."""
    if entry.field == "decisions":
        return "lists"
    if entry.field == "switch":
        return "switches on"
    return "reads" if entry.pin is None else "pins"


def _kind(element: Element) -> str:
    return {"output": "an output", "switch": "a switch"}.get(element.kind, "a decision")


def _not_built(context: Context) -> Iterator[Diagnostic]:
    """`NOT_BUILT_IN_UNIVERSE` at each address the root's run follows that uses an output built
    per universe, a switch or a decision in a universe of another repository or revision than
    its own, the universes it does so in named together. Not in a universe with no effective
    selection, not for what is on a cycle, and not where the output or switch that writes the
    address is itself read in a universe that isn't its own, which is reported where it is
    read."""
    run = context.run
    if run is None:
        return
    found: dict[Resolution, dict[Element, None]] = {}
    for entry, universe in run.reads:
        element = entry.element
        if universe is None or element is None or local(element, universe):
            continue
        if context.selections.get(universe) is None or context.on_cycle(element):
            continue
        misread = entry.owner is not None and not local(entry.owner, universe)
        if misread and (entry.pin is None or entry.field in ("decisions", "switch")):
            continue
        found.setdefault(entry, {})[universe] = None
    for entry, universes in found.items():
        element = entry.element
        assert element is not None
        where = "to" if entry.pin is not None else "in"
        message = (
            f"`{entry.written}` {_used(entry)} {_kind(element)} {where} "
            f"{context.named(universes, entry.file)}, "
        )
        through = read_only(entry.hops)
        if entry.pin is not None and through is None:
            message += (
                "a universe of another repository than its own: a universe builds only what "
                "its own repository holds, at its revision. Pin one of this repository's universes"
            )
        elif through is not None:
            message += (
                f"and it is read through {through}: what is read at a commit is built only in "
                "its own repository's universes. "
                + (
                    "Use a decision of this repository instead"
                    if element.kind == "decision"
                    else "Pin one of them"
                )
            )
        else:
            message += (
                "a universe of another repository than its own: a universe builds only what "
                "its own repository holds, at its revision"
            )
        location = context.at(entry.file, entry.pointer)
        yield context.diagnostic("NOT_BUILT_IN_UNIVERSE", message, location)
