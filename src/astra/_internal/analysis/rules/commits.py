"""Analyses from another commit or repository: a declaration's `commit` is one the repository
that holds the declaring file has (`COMMIT_NOT_FOUND`). And astra-tools' own two: the declared
commit should be an ancestor of the commit the declaration is in or, in the working tree, of
HEAD (`COMMIT_NOT_ANCESTOR`); and every commit the stack gets from a remote can be got
(`REMOTE_UNREACHABLE`).

Binding has followed each declaration and kept what it reached (`stack.Outcome`), and the
URL and commit that couldn't be got. A commit that can't be got is reported on the declaration
of the outermost analysis from a commit on the way to it, in a file of the root's own tree,
which the author can edit, once for each such declaration. A declaration that breaks
`COMMIT_NOT_FOUND`, or whose own commit can't be got, isn't checked by `COMMIT_NOT_ANCESTOR`.

An analysis from a commit is judged only within the stack, as a part of it: a rule broken in
its files is reported by that rule's own module, at its place in the commit's file.
"""

from __future__ import annotations

from collections.abc import Iterator

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Declaration, Identity, Member, Stack
from astra.model.diagnostic import Diagnostic

CODES = frozenset({"COMMIT_NOT_FOUND", "COMMIT_NOT_ANCESTOR", "REMOTE_UNREACHABLE"})


def check(context: Context) -> Iterator[Diagnostic]:
    stack = context.stack
    for member, _ in stack.determined():
        editable = member.identity.commit == stack.root.commit  # the root's own tree
        for declaration in member.declarations.values():
            declared, id_ = declaration.declared, declaration.id
            if declared.commit is None:
                continue
            if declaration.outcome == "absent":
                message = (
                    f"the repository that holds this file has no commit `{declared.commit}`: "
                    "give a full id of one of its commits, or fetch the commit into it"
                )
                at = context.at(member.identity, ("analyses", id_, "commit"))
                yield context.diagnostic("COMMIT_NOT_FOUND", message, at)
                continue
            got = declaration.unreachable is None or declaration.unreachable[1] != declared.commit
            # its own commit was got, for the top of the repository: a declaration of a folder
            # below or above it is wrong whatever its commit, and isn't read at it
            if declared.path is not None and got and declaration.folder == "":
                yield from _ancestor(context, member, declaration)
            unreachable = _unreachable(stack, declaration)
            for url, commit in unreachable if editable else ():
                what = (
                    f"the commit `{commit}`"
                    if (url, commit) == declaration.unreachable
                    else f"`{id_}` leads to the commit `{commit}`, which"
                )
                message = (
                    f"{what} can't be fetched from `{url}`, and no earlier fetch kept it: check "
                    "the URL and the commit, and that git can reach the remote (with --offline, "
                    "nothing is fetched)"
                )
                at = context.at(member.identity, ("analyses", id_))
                yield context.diagnostic("REMOTE_UNREACHABLE", message, at)


def _ancestor(context: Context, member: Member, declaration: Declaration) -> Iterator[Diagnostic]:
    """`COMMIT_NOT_ANCESTOR`, in the repository that holds the declaring file: the declared
    commit is an ancestor of the one the declaration is in, or in the working tree of HEAD."""
    commit = declaration.declared.commit
    assert commit is not None
    holder = member.reader.repo
    assert holder is not None  # NOT_IN_REPOSITORY
    descendant = member.identity.commit or holder.head()
    if descendant is None or holder.is_ancestor(commit, descendant):
        return
    where = "HEAD" if member.identity.commit is None else "the commit this file is in"
    message = (
        f"`{commit}` isn't an ancestor of {where}, `{descendant}`: declare a commit of this "
        "file's history, so that it can't be lost with another branch"
    )
    at = context.at(member.identity, ("analyses", declaration.id, "commit"))
    yield context.diagnostic("COMMIT_NOT_ANCESTOR", message, at)


def _through(stack: Stack, declaration: Declaration) -> list[Identity]:
    """The analysis `declaration` reached, and every analysis it leads to through theirs."""
    found: list[Identity] = []
    todo = [] if declaration.reached is None else [declaration.reached]
    while todo:
        identity = todo.pop()
        if identity not in found:
            found.append(identity)
            todo.extend(
                inner.reached
                for inner in stack.analyses[identity].declarations.values()
                if inner.reached is not None
            )
    return found


def _unreachable(stack: Stack, declaration: Declaration) -> list[tuple[str, str]]:
    """The URLs and commits that can't be got on the way through `declaration`: its own
    analysis's, and those of the declarations of every analysis it leads to."""
    found = [] if declaration.unreachable is None else [declaration.unreachable]
    for identity in _through(stack, declaration):
        for inner in stack.analyses[identity].declarations.values():
            if inner.unreachable is not None and inner.unreachable not in found:
                found.append(inner.unreachable)
    return found
