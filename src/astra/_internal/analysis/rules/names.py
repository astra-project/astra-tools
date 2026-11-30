"""Names: every address resolves, id by id, to an element of the kind its field takes
(`UNRESOLVED_ADDRESS`); and an `artifact` that names a switch names one each of whose cases
names an output other than a switch, or a switch like it (Rules `UNRESOLVED_ADDRESS`).

Binding has resolved every address of every valid file (`stack`): each id before the last
leads, from the folder before it, by an alias of that folder's file or into its child folder of
that name, exactly as it is spelled, and the last names an element the file of the folder
reached declares. An address through an analysis that is undetermined isn't checked, nor one
that stops at an id which breaks a rule of its own (`RESERVED_PATH`,
`DECLARATION_OUTSIDE_REPOSITORY`), nor one written in a sub-analysis's `universes`, which are
no universes (`UNIVERSES_IN_SUB_ANALYSIS`); and one that names nothing names nothing for every
other rule. An entry of `inputs`, or a switch's case, whose id is both an input and an output names
nothing too, but breaks `AMBIGUOUS_ID`, not this rule. A switch is an output (Elements
*switch*), so a message names the kinds a field takes without it. An `artifact` naming a switch
with a case, through nested switches, that names nothing, or a switch on a cycle, isn't judged:
that case's own cause is reported.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import TAKES, Element, Identity, Resolution
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"UNRESOLVED_ADDRESS"})


def check(context: Context) -> Iterator[Diagnostic]:
    for resolution in context.stack.resolutions:
        element = resolution.element
        if context.no_universe(resolution):
            continue
        if element is None and not resolution.undetermined:
            if not _ambiguous(context, resolution):
                yield _unresolved(context, resolution)
        elif resolution.field == "artifact" and element is not None and element.kind == "switch":
            case = _case_on_an_input(context, element)
            if case is not None:
                yield _cites_an_input(context, resolution, case)


def _reached(resolution: Resolution) -> Identity | None:
    """The folder `resolution`'s last id is looked up in; None where a hop leads nowhere."""
    hops = resolution.hops
    if len(hops) < len(resolution.address.analysis) or (hops and hops[-1].outcome != "reached"):
        return None
    return hops[-1].reached if hops else resolution.file


def _ambiguous(context: Context, resolution: Resolution) -> bool:
    """Whether an entry of `inputs`, or a case, reaches an analysis where its id is both an input
    and an output (`AMBIGUOUS_ID`)."""
    reached = _reached(resolution)
    if resolution.field not in ("inputs", "case") or reached is None:
        return False
    member = context.stack.analyses.get(reached)
    if member is None or member.analysis is None:
        return False
    id_ = resolution.address.id
    return id_ in member.analysis.inputs and id_ in member.analysis.outputs


def _unresolved(context: Context, resolution: Resolution) -> Diagnostic:
    address, stack = resolution.address, context.stack
    pointer = resolution.pointer
    reached = _reached(resolution)
    if reached is None:  # an id leads nowhere
        led = len(resolution.hops) - 1
        missing, through = address.segments[led], ".".join(address.segments[:led])
        where = f"`{through}` has" if through else "this analysis's folder has"
        detail = (
            f"{where} no folder `{missing}` (a real directory, spelled exactly so, never a "
            "symlink), and its `astra.yaml` declares no alias of that name"
        )
        if resolution.field == "import":
            pointer = (*pointer, "analysis")
    else:
        through = ".".join(address.analysis)
        where = f"`{through}`" if through else "this analysis"
        member = stack.analyses.get(reached)
        if member is None:
            detail = (
                f"the folder of {where} holds no astra.yaml file: a folder that only groups "
                "analyses declares nothing"
            )
        elif resolution.field == "import" and reached.folder:
            detail = (
                f"{where} is a sub-analysis, and only the root of a repository has universes: "
                "give the address of the root that defines the universe"
            )
            pointer = (*pointer, "analysis")
        elif resolution.field == "import" and reached.commit == resolution.file.commit:
            detail = (
                f"an import names a universe of another repository, read at a commit, and "
                f"{where} is of this one: a pin names this repository's own universes without one"
            )
            pointer = (*pointer, "analysis")
        else:
            kind = " or ".join(taken for taken in TAKES[resolution.field] if taken != "switch")
            detail = f"{where} has no {kind} `{address.id}`"
            if resolution.field == "import":
                pointer = (*pointer, "universe")
    message = f"`{resolution.written}` names nothing: {detail}"
    location = context.at(resolution.file, pointer, resolution.key)
    return context.diagnostic("UNRESOLVED_ADDRESS", message, location)


def _case_on_an_input(context: Context, switch: Element) -> Resolution | None:
    """The first case, of `switch` or of a switch one of its cases names, directly or not, that
    names an input; None where none does, and where one names nothing or a switch on the way is
    on a cycle, as then the switch isn't judged as an `artifact`."""
    found: list[Resolution] = []
    path: list[Element] = []
    seen: set[Element] = set()

    def walk(at: Element) -> bool:  # False: a case names nothing, or a switch is on a cycle
        if at in path or context.on_cycle(at):
            return False
        if at in seen:
            return True
        path.append(at)
        for case in context.stack.switches[at].cases.values():
            target = case.element
            if target is None:
                return False
            if target.kind == "input":
                found.append(case)
            elif target.kind == "switch" and not walk(target):
                return False
        path.pop()
        seen.add(at)
        return True

    return found[0] if walk(switch) and found else None


def _cites_an_input(context: Context, resolution: Resolution, case: Resolution) -> Diagnostic:
    assert case.owner is not None and case.element is not None  # a switch's case on an input
    message = (
        f"`{resolution.written}` names a switch, and `{case.owner.id}`'s case for `{case.option}`, "
        f"`{case.written}`, names an input: evidence cites an output, or a switch each of whose "
        "cases names an output or a switch like it"
    )
    location = context.at(resolution.file, resolution.pointer)
    related = [context.at(case.file, case.pointer)]
    return context.diagnostic("UNRESOLVED_ADDRESS", message, location, related)
