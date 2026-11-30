"""Declared analyses, and the folders an address goes through: each stays inside its repository,
but through a committed gitlink (`DECLARATION_OUTSIDE_REPOSITORY`); and a declaration names a
folder holding an `astra.yaml` file, reached through no symlink (`MISSING_DECLARED_ANALYSIS`).

A declaration whose analysis can't be got isn't checked by `MISSING_DECLARED_ANALYSIS`:
binding gives each declaration, and each id of an address, one outcome (`stack.Outcome`). With
a `commit`, the folder is read at that commit, and measured from the top of the repository that
holds it; with a `url`, it is the top of that repository. In the working tree, a gitlink is one
HEAD has: a folder with a repository of its own that no commit of this one records, as a
submodule added and not yet committed, is outside it.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"DECLARATION_OUTSIDE_REPOSITORY", "MISSING_DECLARED_ANALYSIS"})

_UNCOMMITTED = (
    "holds a repository of its own that no gitlink of this one's HEAD records: commit the "
    "submodule, or declare the analysis by its `url` and a `commit`"
)


def check(context: Context) -> Iterator[Diagnostic]:
    for member, _ in context.stack.determined():
        for declaration in member.declarations.values():
            path, commit = declaration.declared.path, declaration.declared.commit
            field = "url" if path is None else "path"
            at = context.at(member.identity, ("analyses", declaration.id, field))
            if declaration.outcome == "outside":
                if declaration.folder is None:
                    read_at = commit or member.identity.commit
                    top = "working tree" if read_at is None else f"tree at `{read_at}`"
                    message = (
                        f"`{path}` goes above the top of the repository's {top}: declare an "
                        "analysis of another repository by its `url` and a `commit`"
                    )
                else:
                    message = f"`{path}` leads into a folder that {_UNCOMMITTED}"
                yield context.diagnostic("DECLARATION_OUTSIDE_REPOSITORY", message, at)
            elif declaration.outcome == "missing":
                url = declaration.declared.url
                folder = (
                    f"the folder `{declaration.folder or '.'}`" if path else f"the top of `{url}`"
                )
                message = (
                    f"{folder}{'' if commit is None else f' at `{commit}`'} holds no astra.yaml "
                    "file (a symlink, or a path through one, is never followed)"
                )
                yield context.diagnostic("MISSING_DECLARED_ANALYSIS", message, at)
    for resolution in context.stack.resolutions:
        hop = resolution.hops[-1] if resolution.hops else None
        if hop is not None and hop.declaration is None and hop.outcome == "outside":
            message = (
                f"`{resolution.written}` goes through `{hop.id}`, a folder that {_UNCOMMITTED}"
            )
            at = context.at(resolution.file, resolution.pointer, resolution.key)
            yield context.diagnostic("DECLARATION_OUTSIDE_REPOSITORY", message, at)
