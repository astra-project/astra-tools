"""Outputs and switches: no two inputs, outputs and switches of one `astra.yaml` share an id
(`AMBIGUOUS_ID`), and no output or switch reads itself through `inputs` and `cases`, directly or
not, pinned or not (`OUTPUT_CYCLE`).

An output depends on each output or switch an entry of its `inputs` resolves to, and a switch on
each that one of its cases resolves to, taken or not, pinned or not, through any declaration.
Outputs are known by their file's identity, so two spellings of one output, and a declaration
back through `..`, reach one output. An address that names nothing,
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


_MAPS = {"inputs": "an input", "outputs": "an output", "switches": "a switch"}
"""The maps whose entries an address in `inputs` or `cases` can name, and an entry of each."""


def _ambiguous(context: Context) -> Iterator[Diagnostic]:
    """`AMBIGUOUS_ID` at each entry whose id an earlier map of its file has too, with those
    entries as related places."""
    for member, analysis in context.stack.determined():
        maps = {"inputs": analysis.inputs, "outputs": analysis.outputs}
        maps["switches"] = analysis.switches
        seen: dict[str, list[str]] = {}
        for name, entries in maps.items():
            for id_ in entries:
                earlier = seen.setdefault(id_, [])
                if earlier:
                    each = " and ".join(_MAPS[map_] for map_ in (*earlier, name))
                    message = (
                        f"`{id_}` is the id of {each} of this file, and an address in `inputs` "
                        "or `cases` names only one: rename one"
                    )
                    at = context.at(member.identity, (name,), id_)
                    related = [context.at(member.identity, (map_,), id_) for map_ in earlier]
                    yield context.diagnostic("AMBIGUOUS_ID", message, at, related)
                earlier.append(name)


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
