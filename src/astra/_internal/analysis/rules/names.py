"""Names: every address resolves, through the declarations, to an element of the kind its
field takes, an `artifact` to an output and never a switch (Rules `UNRESOLVED_ADDRESS`). No
address names a decision through a declaration with a `commit`; through one, an address without a
pin names only an input or an output with one result.

Binding has resolved every address of every valid file (`stack`). An address through a
declaration whose analysis is undetermined isn't checked, but for a decision through a
declaration with a `commit`, which that declaration alone says names nothing. An address that
names nothing, or that reads through a `commit` what it may not (`Context.names_nothing`), names
nothing for every other rule. An address whose id is an element of more than one kind its field
takes, as an input, an output and a switch can share an id, names nothing too, but breaks
`AMBIGUOUS_ID`, not this rule. A message names the kinds a field takes without a switch, which is
read as the case it takes (Elements *switch*).
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import TAKES, Identity, Resolution
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"UNRESOLVED_ADDRESS"})


def check(context: Context) -> Iterator[Diagnostic]:
    for resolution in context.stack.resolutions:
        through = _through_commit(resolution)
        if through is not None and TAKES[resolution.field] == ("decision",):
            message = (
                f"`{resolution.written}` goes through `{through}`, which has a `commit`: name a "
                "decision of this analysis or of a sub-analysis"
            )
            yield _reported(context, resolution, message)
        elif resolution.element is None:
            if not resolution.undetermined and not _ambiguous(context, resolution):
                yield _unresolved(context, resolution)
        elif context.names_nothing(resolution):  # read without a pin through a `commit`
            assert through is not None
            written = resolution.written
            what = (
                "is a switch" if resolution.element.kind == "switch" else "has results per universe"
            )
            message = (
                f"`{written}` {what}, through `{through}` with a `commit`: pin it, as "
                f"`{written}#<universe>`"
            )
            yield _reported(context, resolution, message)


def _through_commit(resolution: Resolution) -> str | None:
    """The declarations of `resolution`'s chain up to its first with a `commit`, as written;
    None where none has one."""
    for end, declaration in enumerate(resolution.chain, 1):
        if declaration.declared.commit is not None:
            return ".".join(resolution.address.segments[:end])
    return None


def _reached(resolution: Resolution) -> Identity | None:
    """The analysis an address reaches through all its declarations; None where it stops
    before."""
    if len(resolution.chain) < len(resolution.address.declarations):
        return None
    reached = resolution.chain[-1].reached if resolution.chain else resolution.file
    assert reached is not None  # every declaration of a full chain reached its analysis
    return reached


def _ambiguous(context: Context, resolution: Resolution) -> bool:
    """Whether an address reaches, through all its declarations, an analysis where its id is an
    element of more than one kind its field takes (`AMBIGUOUS_ID`)."""
    reached = _reached(resolution)
    if reached is None:
        return False
    analysis, id_ = context.stack.analysis(reached), resolution.address.id
    maps = {"input": analysis.inputs, "output": analysis.outputs, "switch": analysis.switches}
    return sum(id_ in maps[kind] for kind in TAKES[resolution.field] if kind in maps) > 1


def _unresolved(context: Context, resolution: Resolution) -> Diagnostic:
    address, chain = resolution.address, resolution.chain
    through = ".".join(address.segments[: len(chain)])
    reached = _reached(resolution)
    if reached is None:
        missing = address.declarations[len(chain)]
        where = f"`{through}` declares" if through else "this file declares"
        message = f"`{resolution.written}` names nothing: {where} no analysis `{missing}`"
    elif resolution.field == "artifact" and address.id in context.stack.analysis(reached).switches:
        message = f"`{resolution.written}` is a switch: cite an output"
    else:
        kind = " or ".join(taken for taken in TAKES[resolution.field] if taken != "switch")
        where = f"`{through}`" if through else "this analysis"
        message = f"`{resolution.written}` names nothing: {where} has no {kind} `{address.id}`"
    return _reported(context, resolution, message)


def _reported(context: Context, resolution: Resolution, message: str) -> Diagnostic:
    """`UNRESOLVED_ADDRESS` at `resolution`, where it is written."""
    location = context.at(resolution.file, resolution.pointer, resolution.key)
    return context.diagnostic("UNRESOLVED_ADDRESS", message, location)
