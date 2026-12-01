"""Inputs: an input's `path` names a file, or a stand-in for one (`MISSING_INPUT_FILE`), tracked
in the repository it is read in (`INPUT_NOT_TRACKED`), in the folder of its `astra.yaml`,
outside that folder's `results/` and `.astra/` and outside the folder of every sub-analysis
(`MISPLACED_INPUT`); and no declaration's `path` is, or lies inside, the `results/` or `.astra/`
of an `astra.yaml` of the stack (`RESERVED_PATH`).

A path is joined to its file's folder and tidied as text, and names the entry at exactly that
path, a symlink never followed. Each file is read through its own Reader, in the working tree
or at a commit. Stand-ins are those `sources.standins` registers. An input that breaks
`MISSING_INPUT_FILE` isn't checked by `INPUT_NOT_TRACKED`. One whose tidied path goes above the
top breaks `MISPLACED_INPUT` only. A sub-analysis is an `astra.yaml` of the stack read in the
same tree, in a folder below.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator, Sequence

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Member
from astra._internal.documents import document
from astra._internal.sources import paths
from astra._internal.sources.reader import Reader
from astra._internal.sources.standins import StandIn, look, registered
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"MISSING_INPUT_FILE", "INPUT_NOT_TRACKED", "MISPLACED_INPUT", "RESERVED_PATH"})

RESERVED = ("results", ".astra")
"""The folders beside an `astra.yaml` that belong to runners (`RESERVED_PATH`)."""


def check(context: Context) -> Iterator[Diagnostic]:
    standins = registered()
    for member, analysis in context.stack.determined():
        yield from _inputs(context, member, analysis, standins)
        yield from _reserved(context, member, analysis)


def _inputs(
    context: Context, member: Member, analysis: document.Analysis, standins: Sequence[StandIn]
) -> Iterator[Diagnostic]:
    reader, folder = member.reader, member.identity.folder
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
        if path is None:  # above the top: outside its folder, and checked no further
            message = f"`{written}` goes above the top of the repository: {_ELSEWHERE}"
            yield context.diagnostic("MISPLACED_INPUT", message, at)
            continue
        why = _no_file(reader, path, standins)
        if why is not None:
            yield context.diagnostic("MISSING_INPUT_FILE", f"`{written}` {why}", at)
        elif path not in tracked and not any(
            standin.place(path) in tracked and standin.recognises(reader, path)
            for standin in standins
        ):
            message = f"`{written}` isn't tracked in the repository it is read in: `git add` it"
            yield context.diagnostic("INPUT_NOT_TRACKED", message, at)
        why = _misplaced(context, member, path)
        if why is not None:
            yield context.diagnostic("MISPLACED_INPUT", f"`{written}` {why}", at)


_ELSEWHERE = (
    "an input of another `astra.yaml` is read by its address, such as `<declaration>.<input>`"
)


def _no_file(reader: Reader, path: str, standins: Sequence[StandIn]) -> str | None:
    """Why `path` names neither a file nor a stand-in for one; None where it names one."""
    entry = reader.stat(path)
    if entry is not None and entry.kind == "folder":
        return "is a folder: an input is one file, and data in many files is many inputs"
    if entry is not None and entry.kind == "gitlink":
        return (
            "is the top of another repository: data kept there isn't an input, so get it "
            "through an output's recipe, or declare the analysis it belongs to"
        )
    found = look(reader, path, standins)
    if found.standin is not None or found.here:
        return None
    known = ", ".join(standin.name for standin in standins)
    if entry is not None:  # a symlink
        return f"is a symlink, which is never followed, and no stand-in of {known}"
    return f"names no file, and no stand-in of {known}"


def _misplaced(context: Context, member: Member, path: str) -> str | None:
    """Why the file at `path` isn't in the folder of `member`'s `astra.yaml`, outside its
    `results/` and `.astra/` and every sub-analysis's folder; None where it is."""
    folder = member.identity.folder
    if not paths.lies_inside(path, folder):
        return f"is outside the folder of this astra.yaml: {_ELSEWHERE}"
    for name in RESERVED:
        reserved = posixpath.join(folder, name)
        if paths.lies_inside(path, reserved):
            return f"is inside `{reserved}`, which belongs to runners: move it out"
    for other in context.stack.analyses.values():
        inner = other.identity
        if inner.commit == member.identity.commit and paths.lies_inside(inner.folder, folder):
            if paths.lies_inside(path, inner.folder):
                return f"is inside `{inner.folder}`, a sub-analysis's folder: {_ELSEWHERE}"
    return None


def _reserved(
    context: Context, member: Member, analysis: document.Analysis
) -> Iterator[Diagnostic]:
    """`RESERVED_PATH` on each declaration's `path` of `member`'s file, against the files of the
    stack read in the same tree as it: the working tree, or the same commit."""
    reserved = [
        posixpath.join(other.identity.folder, name)
        for other in context.stack.analyses.values()
        if other.identity.commit == member.identity.commit
        for name in RESERVED
    ]
    for id_, declared in analysis.analyses.items():
        if declared.path is None:
            continue
        tidied = paths.join(member.identity.folder, declared.path)
        if tidied is None:
            continue
        for folder in reserved:
            if tidied == folder or paths.lies_inside(tidied, folder):
                where = "is" if tidied == folder else "lies inside"
                message = (
                    f"`{declared.path}` {where} `{folder}`, which belongs to runners: move it out "
                    "of every `results/` and `.astra/`"
                )
                at = context.at(member.identity, ("analyses", id_, "path"))
                yield context.diagnostic("RESERVED_PATH", message, at)
                break
