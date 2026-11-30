"""The folders that lead to the stack's analyses, whose names are the components of addresses:
each is an id (`INVALID_ANALYSIS_FOLDER`); and no input's or declaration's `path`, and no
address, goes into an analysis's `results/` or `.astra/`, under any case of their letters
(`RESERVED_PATH`).

The folders are those on the way to each analysis of the stack from the top of its repository,
whether they hold an `astra.yaml` or only group analyses, and, for a submodule read as an
analysis, those on the way to its gitlink in the repository that holds it (`leading`). Each
tree, the working tree or a commit's, is judged on its own. A folder that leads to no analysis
of the stack isn't looked at, whatever it is named. A name that isn't an id is reported in the
file of the analysis it leads to or, for a submodule's mount point, where the stack goes
through it.

An analysis whose `results/` or `.astra/` a path is in is any folder holding an `astra.yaml`
file, in the stack or not: a look at whether the file is there, which reads nothing of it. An
input's path is judged in the tree its file is read in, and a declaration's where binding reads
it (`Declaration.reserved`): at its `commit`, and in a submodule at the commit its gitlink
records.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import reserved
from astra._internal.documents.grammar import is_id
from astra._internal.sources import paths
from astra._internal.sources.reader import Reader
from astra.model.diagnostic import Diagnostic, Location

CODES = frozenset({"INVALID_ANALYSIS_FOLDER", "RESERVED_PATH"})


def check(context: Context) -> Iterator[Diagnostic]:
    yield from _not_ids(context)
    yield from _reserved(context)


Leading = dict[tuple[str | None, str], Location]
"""Each folder that leads to an analysis of the stack, by its tree's commit and its path from
the top of that tree, with where it is reported."""


def leading(context: Context) -> Leading:
    """The folder of each analysis of the stack below the top of its repository, and each
    gitlink the stack crosses."""
    stack = context.stack
    found: Leading = {}
    for identity in stack.analyses:
        if identity.folder:
            found[identity.commit, identity.folder] = context.at(identity, ())
    for (commit, path), mount in stack.mounts.items():
        found.setdefault((commit, path), context.at(mount.file, mount.pointer))
    return found


def _not_ids(context: Context) -> Iterator[Diagnostic]:
    for (_, path), at in leading(context).items():
        named = [f"`{name}`" for name in path.split("/") if not is_id(name)]
        if not named:
            continue
        message = (
            f"the folder `{path}` leads to an analysis, and {', '.join(named)} "
            f"{'is' if len(named) == 1 else 'are'}n't an id: each folder on the way to an "
            "analysis is a component of its address, made of ASCII letters, digits, `_` and "
            "`-`, with no `-` first. Rename the folder"
        )
        yield context.diagnostic("INVALID_ANALYSIS_FOLDER", message, at)


def _in_reserved(reader: Reader, path: str) -> str | None:
    """The folder that the tidied `path` is, or lies inside, which is the `results` or `.astra`
    of a folder holding an `astra.yaml` file, under any case of its ASCII letters; None where
    there is none."""
    segments = path.split("/")
    for count, name in enumerate(segments):
        if reserved(name):
            entry = reader.stat(posixpath.join(*segments[:count], "astra.yaml"))
            if entry is not None and entry.kind == "file":
                return "/".join(segments[: count + 1])
    return None


def _reserved(context: Context) -> Iterator[Diagnostic]:
    """`RESERVED_PATH` on each input's and each declaration's `path`, and on each address that
    stops at an analysis's `results` folder."""
    for member, analysis in context.stack.determined():
        folder = member.identity.folder
        written = []
        for id_, input_ in analysis.inputs.items():
            tidied = paths.join(folder, input_.path)
            kept = None if tidied is None else _in_reserved(member.reader, tidied)
            written.append((("inputs", id_, "path"), input_.path, tidied, kept, "it"))
        for declaration in member.declarations.values():
            if (path := declaration.declared.path) is not None:
                pointer = ("analyses", declaration.id, "path")
                written.append(
                    (pointer, path, declaration.folder, declaration.reserved, "the analysis")
                )
        for pointer, path, tidied, kept, what in written:
            if kept is not None:
                where = "is" if tidied == kept else "lies inside"
                message = (
                    f"`{path}` {where} `{kept}`, which belongs to runners: move {what} out of "
                    "every analysis's `results/` and `.astra/`"
                )
                yield context.diagnostic(
                    "RESERVED_PATH", message, context.at(member.identity, pointer)
                )
    for resolution in context.stack.resolutions:
        hop = resolution.hops[-1] if resolution.hops else None
        if hop is not None and hop.declaration is None and hop.outcome == "reserved":
            message = (
                f"`{resolution.written}` goes through `{hop.id}`, the results folder of an "
                "analysis, which belongs to runners: no address leads into an analysis's "
                "`results/`, under any case of its letters"
            )
            at = context.at(resolution.file, resolution.pointer, resolution.key)
            yield context.diagnostic("RESERVED_PATH", message, at)
