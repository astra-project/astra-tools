"""Declarations: a declaration's `path` stays in the repository of the declaring file,
neither above its top nor into another repository (`DECLARATION_OUTSIDE_REPOSITORY`), and names
a folder holding an `astra.yaml` file, reached through no symlink, which with a `commit` is the
top of its repository (`MISSING_DECLARED_ANALYSIS`).

A declaration whose analysis can't be got isn't checked by `MISSING_DECLARED_ANALYSIS`:
binding gives each declaration one outcome (`stack.Outcome`). With a `commit`, the folder
is read at that commit; with a `url`, it is the top of that repository.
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
            folder = declaration.folder
            if declaration.outcome == "outside":
                where = (
                    "goes above the top of this file's repository"
                    if folder is None
                    else f"leads to `{folder}`, in another repository than this file's"
                )
                message = (
                    f"`{path}` {where}: declare the analysis at the top of another repository "
                    "by its `url` and a `commit`"
                )
                yield context.diagnostic("DECLARATION_OUTSIDE_REPOSITORY", message, at)
            elif declaration.outcome == "missing" and commit is not None and folder:
                top = paths.to_top(member.identity.folder)
                message = (
                    "with a `commit`, a declaration names the analysis at the top of a "
                    f"repository, and `{folder}` is below it: declare the top, `{top}` from this "
                    "file's folder, at that commit, and reach the folder through it"
                )
                yield context.diagnostic("MISSING_DECLARED_ANALYSIS", message, at)
            elif declaration.outcome == "missing":
                url = declaration.declared.url
                where = f"the folder `{folder or '.'}`" if path else f"the top of `{url}`"
                message = (
                    f"{where}{'' if commit is None else f' at `{commit}`'} holds no astra.yaml "
                    "file (a symlink, or a path through one, is never followed)"
                )
                yield context.diagnostic("MISSING_DECLARED_ANALYSIS", message, at)
