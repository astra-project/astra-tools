"""Pins: every pin names a universe of the analysis at the top of the repository its element is
read from, in the working tree or at the commit it is read at (`UNKNOWN_PIN_UNIVERSE`); and every
pinned address names, in its pin's universe, an input, an output with a result there, or a switch
that takes there a case naming one of these, a pinned address or another such switch
(`PIN_NOT_IDENTIFIED`), in `inputs`, in `cases` and in `artifact`.

Neither is judged on a pinned address that names nothing, nor where the analysis at the top is
undetermined. The second isn't judged where the pin names no universe or one with no selections,
nor where what it names is on a cycle or undetermined in that universe: there the cause is
reported.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.universes import own_universes
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"UNKNOWN_PIN_UNIVERSE", "PIN_NOT_IDENTIFIED"})


def check(context: Context) -> Iterator[Diagnostic]:
    yield from _unknown(context)
    yield from _not_identified(context)


def _unknown(context: Context) -> Iterator[Diagnostic]:
    """Each pin whose element's top analysis has no universe with its id."""
    stack = context.stack
    for entry in stack.resolutions:
        pin, element = entry.pin, entry.element
        if pin is None or element is None or context.pins[entry] is not None:
            continue
        top = element.analysis.top
        member = stack.analyses.get(top)
        if member is None or member.analysis is None:  # undetermined
            continue
        if top == entry.file.top:
            where = "the analysis at the top of this file's repository"
        else:
            through = ".".join(entry.address.declarations)
            where = f"the analysis `{through}` leads to, at the top of its repository,"
        universes = ", ".join(f"`{u.id}`" for u in own_universes(stack, top)) or "none"
        message = (
            f"the pin `#{pin}` of `{entry.written}` names no universe: {where} has no universe "
            f"`{pin}` (its universes: {universes})"
        )
        yield context.diagnostic(
            "UNKNOWN_PIN_UNIVERSE", message, context.at(entry.file, entry.pointer)
        )


def _not_identified(context: Context) -> Iterator[Diagnostic]:
    """Each pinned address of an output or a switch that has no result in the universe its pin
    names, with the switch that has no case there."""
    for entry in context.stack.resolutions:
        element = entry.element
        if entry.pin is None or element is None or element.kind == "input":
            continue
        if context.on_cycle(element):
            continue
        universe = context.pins[entry]
        if universe is None or context.selections.get(universe) is None:
            continue
        if context.has_result(element, universe) is not False:
            continue
        cause = context.meaning.cause(element, universe)
        assert cause is not None  # what has no result has a switch with no case on its way
        named = context.named([universe], entry.file)
        where = context.named([cause.universe], cause.switch.analysis)
        message = (
            f"`{entry.written}` pins `{entry.address}` to {named}, where it has no result: "
            f"`{cause.switch.id}` has no case in {where} for `{cause.option}`, the option its "
            "decision selects there. Pin a universe where it has one"
        )
        location = context.at(entry.file, entry.pointer)
        yield context.diagnostic("PIN_NOT_IDENTIFIED", message, location)
