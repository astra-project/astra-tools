"""Inputs: an input's `path` names a file, or a stand-in for one (`MISSING_INPUT_FILE`),
tracked in the repository that holds its analysis (`INPUT_NOT_TRACKED`), in the folder of its
`astra.yaml`, outside that folder's `results/` and `.astra/` and the folder of every
sub-analysis (`MISPLACED_INPUT`); and no declaration's `path` is, or lies inside, the
`results/` or `.astra/` of an analysis of the stack (`RESERVED_PATH`).

A path is joined to its file's folder and tidied as text, and names the entry at exactly that
path, a symlink never followed. Each analysis is read through its own Reader, in the working tree
or at a commit. Stand-ins are those `sources.standins` registers. An input that breaks
`MISSING_INPUT_FILE` isn't checked by `INPUT_NOT_TRACKED`. One whose tidied path goes above the
top breaks `MISPLACED_INPUT` only. An analysis's sub-analyses are the analyses of the stack read
in the same tree as it whose folders lie inside its own (`sub_analyses`).
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator, Sequence

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Identity, Member, Stack
from astra._internal.documents import document
from astra._internal.sources import paths
from astra._internal.sources.reader import Reader
from astra._internal.sources.standins import StandIn, look, registered
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"MISSING_INPUT_FILE", "INPUT_NOT_TRACKED", "MISPLACED_INPUT", "RESERVED_PATH"})

RESERVED = ("results", ".astra")
"""The folders of an analysis that belong to runners (`MISPLACED_INPUT`, `RESERVED_PATH`)."""


def check(context: Context) -> Iterator[Diagnostic]:
    standins = registered()
    for member, analysis in context.stack.determined():
        yield from _inputs(context, member, analysis, standins)
        yield from _reserved(context, member, analysis)


def _inputs(
    context: Context, member: Member, analysis: document.Analysis, standins: Sequence[StandIn]
) -> Iterator[Diagnostic]:
    reader, folder = member.reader, member.identity.folder
    inner = sub_analyses(context.stack, member.identity)
    joined = {id_: paths.join(folder, input_.path) for id_, input_ in analysis.inputs.items()}
    places = {
        place
        for path in joined.values()
        if path is not None
        for place in (path, *(standin.place(path) for standin in standins))
    }
    tracked = reader.tracked(places)
    for id_, input_ in analysis.inputs.items():
        path, written = joined[id_], input_.path
        at = context.at(member.identity, ("inputs", id_, "path"))
        if path is None:  # above the top: outside its analysis, and checked no further
            message = f"`{written}` goes above the top of the repository"
            yield context.diagnostic("MISPLACED_INPUT", message, at)
            continue
        why = _no_file(reader, path, standins)
        if why is not None:
            yield context.diagnostic("MISSING_INPUT_FILE", f"`{written}` {why}", at)
        elif path not in tracked and not any(
            standin.place(path) in tracked and standin.recognises(reader, path)
            for standin in standins
        ):
            message = (
                f"`{written}` isn't tracked in the repository that holds this analysis: `git "
                "add` it (a file kept in another repository, such as a submodule, is never "
                "tracked here)"
            )
            yield context.diagnostic("INPUT_NOT_TRACKED", message, at)
        why = _misplaced(folder, path, inner)
        if why is not None:
            yield context.diagnostic("MISPLACED_INPUT", f"`{written}` {why}", at)


def sub_analyses(stack: Stack, identity: Identity) -> list[str]:
    """The folders of the sub-analyses of the analysis known by `identity`, at any depth: those
    of the analyses of the stack read in the same tree as it, the working tree or the same
    commit, that lie inside its folder. They are sorted, so of those a path lies inside, the
    outermost comes first."""
    return sorted(
        other.folder
        for other in stack.analyses
        if other.commit == identity.commit and paths.lies_inside(other.folder, identity.folder)
    )


def _no_file(reader: Reader, path: str, standins: Sequence[StandIn]) -> str | None:
    """Why `path` names neither a file nor a stand-in for one; None where it names one."""
    entry = reader.stat(path)
    if entry is not None and entry.kind == "folder":
        return "is a folder: an input is one file, and data in many files is many inputs"
    if entry is not None and entry.kind == "gitlink":
        return (
            "is a submodule: data kept in another repository isn't an input, so get it "
            "through an output's recipe, or declare the analysis it belongs to by its `url` "
            "and a `commit`"
        )
    found = look(reader, path, standins)
    if found.standin is not None or found.here:
        return None
    known = ", ".join(standin.name for standin in standins)
    if entry is not None:  # a symlink
        return f"is a symlink, which is never followed, and no stand-in of {known}"
    return f"names no file, and no stand-in of {known}"


def _misplaced(folder: str, path: str, inner: Sequence[str]) -> str | None:
    """Why the file at `path` isn't the input of the analysis whose folder is `folder` and whose
    sub-analyses' folders are `inner`; None where it is."""
    if not paths.lies_inside(path, folder):
        return f"is outside this analysis's folder: {_ELSEWHERE}"
    for name in RESERVED:
        if paths.lies_inside(path, posixpath.join(folder, name)):
            return f"is in `{name}/`, which belongs to runners"
    for sub in inner:
        if paths.lies_inside(path, sub):
            return f"is in the sub-analysis `{sub}`: {_ELSEWHERE}"
    return None


_ELSEWHERE = "read another analysis's input by its address"


def _reserved(
    context: Context, member: Member, analysis: document.Analysis
) -> Iterator[Diagnostic]:
    """`RESERVED_PATH` on each declaration's `path` in `member`'s file, against the analyses
    read in the same tree as it: the working tree, or the same commit."""
    reserved = [
        posixpath.join(other.identity.folder, name)
        for other in context.stack.analyses.values()
        if other.identity.commit == member.identity.commit
        for name in RESERVED
    ]
    for id_, declared in analysis.analyses.items():
        path = declared.path
        tidied = None if path is None else paths.join(member.identity.folder, path)
        if tidied is None:
            continue
        for folder in reserved:
            if tidied == folder or paths.lies_inside(tidied, folder):
                where = "is" if tidied == folder else "lies inside"
                message = f"`{path}` {where} `{folder}`, which belongs to runners"
                at = context.at(member.identity, ("analyses", id_, "path"))
                yield context.diagnostic("RESERVED_PATH", message, at)
                break
