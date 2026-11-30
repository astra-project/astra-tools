"""Outputs: no output, a switch included, reads itself through `inputs` and `cases`, directly or
not, pinned or not (`OUTPUT_CYCLE`).

An output depends on each output or switch an entry of its `inputs` resolves to, and a switch on
each that one of its cases resolves to, taken or not, pinned or not, by any address (Elements
*switch*). Outputs are known by their analysis's identity, so two spellings of one output, a
folder's name and an alias, reach one output. An address that names nothing, or goes through an
undetermined analysis, depends on nothing. For an output or a switch on a cycle, no other rule
on its results, or on what reads it, is checked (`Context.on_cycle`): the breach is reported as
`OUTPUT_CYCLE` alone.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"OUTPUT_CYCLE"})


def check(context: Context) -> Iterator[Diagnostic]:
    """`OUTPUT_CYCLE` at each entry of `inputs`, and each case, that lies on a cycle: the output
    or switch it names leads back to the one that writes it (`Context.depends`)."""
    reads = context.depends
    graph = {owner: [element for element, _ in entries] for owner, entries in reads.items()}
    for owner, entries in reads.items():
        for element, entry in entries:
            back = _path(graph, element, owner)
            if back is None:
                continue
            steps = " → ".join(
                f"`{output.id}`"
                if output.analysis == entry.file
                else f"`{output.id}` of `{output.analysis}`"
                for output in (owner, *back)
            )
            message = f"`{owner.id}` depends on itself through `{entry.written}`: {steps}"
            yield context.diagnostic("OUTPUT_CYCLE", message, context.at(entry.file, entry.pointer))


def _path(
    graph: Mapping[Element, Sequence[Element]], start: Element, end: Element
) -> list[Element] | None:
    """The shortest path of outputs and switches from `start` to `end`, both included; None if
    there is none."""
    before: dict[Element, Element | None] = {start: None}
    todo = [start]
    while todo:
        current = todo.pop(0)
        if current == end:
            path = [current]
            while (previous := before[path[-1]]) is not None:
                path.append(previous)
            return path[::-1]
        for following in graph.get(current, ()):
            if following not in before:
                before[following] = current
                todo.append(following)
    return None
