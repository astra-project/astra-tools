"""Pins: every pin names a universe of the analysis at the top of the repository its element is
read from (`UNKNOWN_PIN_UNIVERSE`); and every pinned output, or switch, has a result in the
universe it is pinned to, in `inputs`, in `cases` and in `artifact` (`PIN_NOT_IDENTIFIED`).

The first is judged on every pin written whose reference names something. The second is judged
on every pin written, whether anything reaches it or not; not where the pin names no universe or
one with no effective selection, nor where the target is on a cycle or undetermined in that
universe: there the cause is reported.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.sources import paths
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"UNKNOWN_PIN_UNIVERSE", "PIN_NOT_IDENTIFIED"})


def check(context: Context) -> Iterator[Diagnostic]:
    yield from _unknown(context)
    yield from _no_result(context)


def _unknown(context: Context) -> Iterator[Diagnostic]:
    """Each pin whose reference names an element, where the analysis at the top of the repository
    the element is read from has no universe of its id. The message names that top: from the
    file's folder where it is the top of the file's own repository, at the file's commit, and
    otherwise by the declarations of the address that reach it."""
    for entry in context.stack.resolutions:
        pin, element = entry.pin, entry.element
        if pin is None or element is None or context.pins[entry] is not None:
            continue
        top = element.analysis.top
        if top == entry.file.top:
            named = f"the top of this repository, `{paths.to_top(entry.file.folder)}`,"
        else:
            end = next(i for i, d in enumerate(entry.chain, 1) if d.reached == top)
            through = ".".join(declaration.id for declaration in entry.chain[:end])
            named = f"`{through}`, the top of its repository,"
        message = f"{named} has no universe `{pin}`: pin one of its universes"
        location = context.at(entry.file, entry.pointer)
        yield context.diagnostic("UNKNOWN_PIN_UNIVERSE", message, location)


def _no_result(context: Context) -> Iterator[Diagnostic]:
    """Each pinned reference to an output or a switch that has no result in the universe its pin
    names, with the switch that has no case there."""
    for entry in context.stack.resolutions:
        element = entry.element
        if entry.pin is None or entry.field not in ("inputs", "case", "artifact"):
            continue
        if element is None or element.kind == "input" or context.on_cycle(element):
            continue
        universe = context.pins[entry]
        if universe is None or context.selections.get(universe) is None:
            continue
        if context.meaning.has_result(element, universe) is not False:
            continue
        cause = context.meaning.cause(element, universe)
        assert cause is not None  # what has no result has a switch with no case on its way
        named = context.named([cause.universe], entry.file)
        message = (
            f"`{entry.written}` has no result: `{cause.switch.id}` has no case for "
            f"`{cause.option}` in {named}; pin a universe where it has one"
        )
        location = context.at(entry.file, entry.pointer)
        yield context.diagnostic("PIN_NOT_IDENTIFIED", message, location)
