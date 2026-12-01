"""Names (Rules `UNRESOLVED_ADDRESS`): every address resolves, through the declarations, to an
element of the kind its field takes; a decision is named only through declarations with no
`commit`, as one of the analysis or of one of its sub-analyses; and through a declaration with a
`commit`, an address without a pin names only an input or an output with one result.

Binding has resolved every address of every valid file (`stack`); an address through a
declaration whose analysis is undetermined isn't checked, and one that names nothing names nothing
for every other rule, but a decision named through a declaration with a `commit`, which is never
one of the analysis's, whether that analysis can be read or not. An entry of `inputs`, or a
switch's case, whose id is that of two of an input, an output and a switch names nothing too,
but breaks `AMBIGUOUS_ID`, not this rule.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import TAKES, Declaration, Resolution
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"UNRESOLVED_ADDRESS"})


def check(context: Context) -> Iterator[Diagnostic]:
    for resolution in context.stack.resolutions:
        element, through = resolution.element, from_commit(resolution.chain)
        if through is not None and resolution.field in ("decisions", "decision", "selection"):
            # whatever lies beyond, as no decision of this analysis does
            detail = "a decision is named only as one of this analysis or of its sub-analyses"
        elif element is None:
            if not resolution.undetermined and not _ambiguous(context, resolution):
                yield _unresolved(context, resolution)
            continue
        elif (
            through is not None
            and resolution.pin is None
            and (element.kind == "switch" or element in context.per_universe)
        ):
            kind = "a switch" if element.kind == "switch" else "an output with results per universe"
            detail = (
                f"it names {kind}, and without a pin an address through it names only an input "
                "or an output with one result: pin one of that analysis's universes"
            )
        else:
            continue
        message = f"`{resolution.written}` goes through {read_only(through)}: {detail}"
        location = context.at(resolution.file, resolution.pointer, resolution.key)
        yield context.diagnostic("UNRESOLVED_ADDRESS", message, location)


def from_commit(chain: tuple[Declaration, ...]) -> tuple[Declaration, ...] | None:
    """`chain` up to its first declaration with a `commit`; None where it has none."""
    end = next((i for i, d in enumerate(chain, 1) if d.declared.commit is not None), None)
    return None if end is None else chain[:end]


def read_only(through: tuple[Declaration, ...]) -> str:
    """`through`, whose last declaration has a `commit`, and that it leads to an analysis only
    read, as a message says it."""
    spelled = ".".join(declaration.id for declaration in through)
    how = "by `url` and `commit`" if through[-1].declared.url is not None else "with a `commit`"
    return f"`{spelled}`, declared {how}, whose analysis is only read"


def _ambiguous(context: Context, resolution: Resolution) -> bool:
    """Whether an entry of `inputs`, or a case, reaches, through all its declarations, a file
    where its id is that of two of an input, an output and a switch (`AMBIGUOUS_ID`)."""
    if resolution.field not in ("inputs", "case"):
        return False
    if len(resolution.chain) < len(resolution.address.declarations):
        return False
    reached = resolution.chain[-1].reached if resolution.chain else resolution.file
    assert reached is not None  # every declaration of a full chain reached its analysis
    analysis, id_ = context.stack.analysis(reached), resolution.address.id
    return sum(id_ in each for each in (analysis.inputs, analysis.outputs, analysis.switches)) > 1


def _unresolved(context: Context, resolution: Resolution) -> Diagnostic:
    address, chain = resolution.address, resolution.chain
    through = ".".join(address.segments[: len(chain)])
    if len(chain) < len(address.declarations):
        missing = address.declarations[len(chain)]
        where = f"`{through}` declares" if through else "this file declares"
        detail = f"{where} no analysis `{missing}`"
    else:
        reached = chain[-1].reached if chain else resolution.file
        assert reached is not None  # every declaration of a full chain reached its analysis
        where = f"`{through}`" if through else "this analysis"
        if (
            resolution.field == "artifact"
            and address.id in context.stack.analysis(reached).switches
        ):
            detail = (
                f"`{address.id}` is a switch of {where}, and evidence cites an output: cite the "
                "output that reads it"
            )
        else:
            kind = " or ".join(TAKES[resolution.field])
            detail = f"{where} has no {kind} `{address.id}`"
    message = f"`{resolution.written}` names nothing: {detail}"
    location = context.at(resolution.file, resolution.pointer, resolution.key)
    return context.diagnostic("UNRESOLVED_ADDRESS", message, location)
