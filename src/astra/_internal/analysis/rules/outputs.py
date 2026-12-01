"""Outputs: no two inputs, outputs and switches of one file share an id (`AMBIGUOUS_ID`), and
no output or switch reads itself through `inputs` and `cases`, directly or not, pinned or not
(`OUTPUT_CYCLE`).

An output depends on each output or switch an entry of its `inputs` resolves to, and a switch on
each that one of its cases resolves to, taken or not, pinned or not, through any declaration
(Elements *switch*). Outputs are known by their analysis's identity, so two spellings of one
output, and a declaration back through `..`, reach one output. An address that names nothing,
or goes through an undetermined analysis, depends on nothing. For an output or a switch on a
cycle, no other rule on its results' places, or on what reads it, is checked
(`Context.on_cycle`): the breach is reported as `OUTPUT_CYCLE` alone.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"AMBIGUOUS_ID", "OUTPUT_CYCLE"})


def check(context: Context) -> Iterator[Diagnostic]:
    yield from _ambiguous(context)
    yield from _cycles(context)


_KINDS = (("input", "inputs"), ("output", "outputs"), ("switch", "switches"))
"""Each kind an address in `inputs` or `cases` can name, and the map of its entries."""


def _ambiguous(context: Context) -> Iterator[Diagnostic]:
    """`AMBIGUOUS_ID` at the last entry that shares its id, related to the others."""
    for member, analysis in context.stack.determined():
        maps: dict[str, Mapping[str, object]] = {
            "inputs": analysis.inputs,
            "outputs": analysis.outputs,
            "switches": analysis.switches,
        }
        ids = dict.fromkeys(id_ for _, field in _KINDS for id_ in maps[field])
        for id_ in ids:
            sharing = [(kind, field) for kind, field in _KINDS if id_ in maps[field]]
            if len(sharing) < 2:
                continue
            kinds = " and the ".join(kind for kind, _ in sharing)
            message = (
                f"the {kinds} `{id_}` share an id, and `inputs` and `cases` take each: rename "
                "all but one"
            )
            places = [context.at(member.identity, (field,), id_) for _, field in sharing]
            yield context.diagnostic("AMBIGUOUS_ID", message, places[-1], places[:-1])


def _cycles(context: Context) -> Iterator[Diagnostic]:
    """`OUTPUT_CYCLE` at each entry of `inputs`, and each case, that lies on a cycle: the output
    or switch it names leads back to the one that writes it (`Context.depends`)."""
    reads = context.depends
    graph = {owner: [element for element, _ in entries] for owner, entries in reads.items()}
    for owner, entries in reads.items():
        for element, entry in entries:
            back = _path(graph, element, owner)
            if back is None:
                continue
            steps = " → ".join(context.named([output], entry.file) for output in (owner, *back))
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
