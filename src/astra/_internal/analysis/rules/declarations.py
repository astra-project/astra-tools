"""Declared analyses: a declaration's `path` stays inside its own repository, going neither above
its top nor into another repository through a gitlink (`DECLARATION_OUTSIDE_REPOSITORY`), and
names a folder holding an `astra.yaml` file, reached through no symlink
(`MISSING_DECLARED_ANALYSIS`).

A declaration whose analysis can't be got isn't checked by `MISSING_DECLARED_ANALYSIS`:
binding gives each declaration one outcome (`stack.Outcome`). With a `commit`, the `path` names
the top of the repository that holds the declaring file, read at that commit, and a folder below
the top breaks `MISSING_DECLARED_ANALYSIS`; with a `url`, it is the top of that repository.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.sources import paths
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"DECLARATION_OUTSIDE_REPOSITORY", "MISSING_DECLARED_ANALYSIS"})


def check(context: Context) -> Iterator[Diagnostic]:
    for member, _ in context.stack.determined():
        for declaration in member.declarations.values():
            path, commit = declaration.declared.path, declaration.declared.commit
            field = "url" if path is None else "path"
            at = context.at(member.identity, ("analyses", declaration.id, field))
            if path is not None and declaration.folder is None:
                message = (
                    f"`{path}` goes above the top of the repository: declare another repository "
                    "by `url` and `commit`"
                )
                yield context.diagnostic("DECLARATION_OUTSIDE_REPOSITORY", message, at)
            elif declaration.outcome == "outside":
                message = f"`{path}` is in another repository: declare it by `url` and `commit`"
                yield context.diagnostic("DECLARATION_OUTSIDE_REPOSITORY", message, at)
            elif declaration.outcome == "missing" and commit is not None and declaration.folder:
                top = paths.to_top(member.identity.folder)
                message = (
                    f"with a `commit`, declare the top of the repository, `{top}`, not `{path}`"
                )
                yield context.diagnostic("MISSING_DECLARED_ANALYSIS", message, at)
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
