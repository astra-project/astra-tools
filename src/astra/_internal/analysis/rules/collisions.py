"""Names that collide, as two do that differ only in the case of their ASCII letters (Elements
*collide*; `AMBIGUOUS_ID`): the keys of one map, and the ids of an analysis's inputs and outputs,
which share a namespace; the folders of one folder that both lead to analyses of the stack; and
an alias and a child folder that holds or leads to an analysis, unless the alias is that folder.

Every map of an `astra.yaml` is judged: its inputs and outputs together, its decisions, each
decision's options, its universes and each one's `decisions`, its `analyses`, each switch's
`cases`, its prior insights and its findings. A collision is reported at each key after the
first, with the first as a related place.

The folders are those that lead to the stack's analyses (`folders.leading`), each tree judged
on its own; two that collide are reported at each, with the other as a related place. Binding
has found the aliases that hide a folder (`stack.Shadow`), by a look at the folders that adds
nothing to the stack.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterable, Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.rules.folders import leading
from astra._internal.analysis.stack import Identity, Pointer
from astra._internal.documents import document
from astra._internal.documents.grammar import fold
from astra.model.diagnostic import Diagnostic, Location

CODES = frozenset({"AMBIGUOUS_ID"})


def check(context: Context) -> Iterator[Diagnostic]:
    for member, analysis in context.stack.determined():
        for what, keys in _maps(analysis):
            yield from _collisions(context, member.identity, what, keys)
    yield from _siblings(context)
    yield from _shadows(context)


Keys = list[tuple[Pointer, str]]
"""The keys of one namespace, each with the map that holds it, in the file's order."""


def _maps(analysis: document.Analysis) -> Iterator[tuple[str, Keys]]:
    """Each namespace of `analysis`'s file, as a message names it, with its keys."""

    def keys(pointer: Pointer, entries: Iterable[str]) -> Keys:
        return [(pointer, key) for key in entries]

    shared = [*keys(("inputs",), analysis.inputs), *keys(("outputs",), analysis.outputs)]
    yield "inputs and outputs, which share their ids", shared
    for name in ("decisions", "universes", "analyses", "prior_insights", "findings"):
        yield f"`{name}`", keys((name,), getattr(analysis, name))
    for id_, decision in analysis.decisions.items():
        yield f"options of `{id_}`", keys(("decisions", id_, "options"), decision.options)
    for id_, output in analysis.outputs.items():
        yield f"cases of `{id_}`", keys(("outputs", id_, "cases"), output.cases)
    for id_, universe in analysis.universes.items():
        yield f"`decisions` of `{id_}`", keys(("universes", id_, "decisions"), universe.decisions)


def _collisions(context: Context, file: Identity, what: str, keys: Keys) -> Iterator[Diagnostic]:
    first: dict[str, tuple[Pointer, str]] = {}
    for pointer, key in keys:
        standing = first.setdefault(fold(key), (pointer, key))
        if standing == (pointer, key):
            continue
        how = (
            "share an id"
            if standing[1] == key
            else "differ only in the case of their letters, and names are compared ignoring "
            "ASCII case"
        )
        message = f"`{standing[1]}` and `{key}`, among the {what}, {how}: rename one"
        related = context.at(file, standing[0], standing[1])
        yield context.diagnostic("AMBIGUOUS_ID", message, context.at(file, pointer, key), [related])


def _siblings(context: Context) -> Iterator[Diagnostic]:
    """`AMBIGUOUS_ID` at each of two folders of one folder, both on the way to an analysis of
    the stack in one tree, whose names differ only in the case of their ASCII letters."""
    first: dict[tuple[str | None, str], Location] = {}  # each folder on the way, a prefix
    for (commit, path), at in leading(context).items():
        segments = path.split("/")
        for count in range(1, len(segments) + 1):
            first.setdefault((commit, "/".join(segments[:count])), at)
    folded: dict[tuple[str | None, str, str], list[str]] = {}
    for commit, path in first:
        parent, name = posixpath.split(path)
        folded.setdefault((commit, parent, fold(name)), []).append(path)
    for (commit, _, _), colliding in folded.items():
        for path in colliding if len(colliding) > 1 else ():
            others = [other for other in colliding if other != path]
            message = (
                f"the folders `{path}` and {', '.join(f'`{other}`' for other in others)} both "
                "lead to analyses, and their names differ only in the case of their letters: "
                "names are compared ignoring ASCII case. Rename one"
            )
            related = [first[commit, other] for other in others]
            yield context.diagnostic("AMBIGUOUS_ID", message, first[commit, path], related)


def _shadows(context: Context) -> Iterator[Diagnostic]:
    for shadow in context.stack.shadows:
        folder = posixpath.join(shadow.owner.folder, shadow.folder)
        message = (
            f"the alias `{shadow.id}` and the folder `{folder}`, which holds or leads to an "
            "analysis, have one name ignoring ASCII case, and aren't one folder of one tree: "
            "an address couldn't tell them apart. Rename the alias"
        )
        at = context.at(shadow.owner, ("analyses",), shadow.id)
        yield context.diagnostic("AMBIGUOUS_ID", message, at)
