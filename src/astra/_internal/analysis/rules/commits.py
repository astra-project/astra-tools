"""Analyses from a commit: a declaration's `commit` is one the repository that holds the
declaring file has (`COMMIT_NOT_FOUND`); and an analysis from a commit, one a gitlink selects
included, is valid in its stack there (`DECLARED_ANALYSIS_INVALID`). And astra-tools' own two:
the declared commit should be an ancestor of the commit the declaration is in or, in the working
tree, of HEAD (`COMMIT_NOT_ANCESTOR`); and every commit the stack gets from a remote can be got
(`REMOTE_UNREACHABLE`).

Binding has followed each declaration and each address and kept what they reached
(`stack.Outcome`), and the URL and commit that couldn't be got. What leads out of a file's tree
is an entry (`Entry`): a declaration with a `commit` or a `url`, one whose `path` crosses a
gitlink, and an address at each gitlink it crosses by a folder's name, which no declaration
stands for, in whichever tree the gitlink is. A commit that can't be got is reported at the
entry on the way to it in a file of the stack's own tree, which the author can edit, once for
each. A declaration that breaks
`COMMIT_NOT_FOUND`, or whose own commit can't be got, isn't checked by `COMMIT_NOT_ANCESTOR`;
an entry whose analysis can't be got, or on the way through which a commit can't be got, isn't
checked by `DECLARED_ANALYSIS_INVALID`, nor is an analysis from a commit whose file breaks
`UNSUPPORTED_SPEC_VERSION`.

An analysis from a commit is judged on its own: validated there, in a stack that starts with the
root of its repository and its own file. A `MUST` that makes it invalid is reported twice:
`DECLARED_ANALYSIS_INVALID` at the entry, and the rule's own code at its place in the commit's
file. Where the rule is one this pass finds too, `validate` reports it once. A `MUST` that only
this pass finds in a commit's files adds no `DECLARED_ANALYSIS_INVALID`: it is reported under its
own code, with the entries that lead to its tree as related places (`related`).
"""

from __future__ import annotations

import importlib.metadata
import json
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Declaration, Identity, Member, Stack
from astra._internal.sources import cache
from astra._internal.sources.reader import CommitReader
from astra.model import to_json
from astra.model.diagnostic import Diagnostic, Location

CODES = frozenset(
    {"COMMIT_NOT_FOUND", "COMMIT_NOT_ANCESTOR", "REMOTE_UNREACHABLE", "DECLARED_ANALYSIS_INVALID"}
)


@dataclass(frozen=True)
class Entry:
    """What leads out of a file's tree, to an analysis read at a commit."""

    file: Identity  # the analysis whose file writes it
    at: Location
    named: str  # as a message names it
    reached: Identity | None  # the analysis it leads to; None where it leads to none
    unreachable: tuple[str | None, str] | None  # the URL and commit of its own that can't be got
    declaration: Declaration | None = None  # None for an address


def entries(context: Context) -> Iterator[Entry]:
    """Each entry of each valid file: its declarations that leave its tree; then, for each
    gitlink one of its addresses crosses by a folder's name, the first address to do so, with
    the analysis it reaches in that submodule: as far as folders' names lead there, up to the
    next gitlink or alias."""
    stack = context.stack
    for member, _ in stack.determined():
        for declaration in member.declarations.values():
            if declaration.snapshot:
                yield Entry(
                    member.identity,
                    context.at(member.identity, ("analyses", declaration.id)),
                    f"`{declaration.id}`",
                    declaration.reached,
                    declaration.unreachable,
                    declaration,
                )
    seen: set[tuple[Identity, Identity | None, tuple[str | None, str] | None]] = set()
    for resolution in stack.resolutions:
        hops = resolution.hops
        for index, crossing in enumerate(hops):
            if not crossing.snapshot or crossing.declaration is not None:
                continue
            reached = crossing.reached
            for hop in hops[index + 1 :]:
                if hop.declaration is not None or hop.snapshot or hop.reached is None:
                    break
                reached = hop.reached
            target = reached if reached in stack.analyses else None
            key = (resolution.file, target, crossing.unreachable)
            if key not in seen:
                seen.add(key)
                yield Entry(
                    resolution.file,
                    context.at(resolution.file, resolution.pointer, resolution.key),
                    f"`{resolution.written}`",
                    target,
                    crossing.unreachable,
                )


def check(context: Context) -> Iterator[Diagnostic]:
    stack = context.stack
    beyond = _Beyond(stack)
    for entry in entries(context):
        member, declaration = stack.analyses[entry.file], entry.declaration
        declared = None if declaration is None else declaration.declared
        if declaration is not None and declaration.outcome == "absent":
            assert declared is not None
            message = (
                f"the repository that holds this file has no commit `{declared.commit}`: "
                "give a full id of one of its commits, or fetch the commit into it"
            )
            at = context.at(entry.file, ("analyses", declaration.id, "commit"))
            yield context.diagnostic("COMMIT_NOT_FOUND", message, at)
            continue
        if declaration is not None and declared is not None and declared.commit is not None:
            got = entry.unreachable is None or entry.unreachable[1] != declared.commit
            if declared.path is not None and got:  # its own commit was got
                yield from _ancestor(context, member, declaration)
        unreachable = beyond.unreachable(entry)
        editable = entry.file.commit == stack.root.commit  # the stack's own tree
        for url, commit in unreachable if editable else ():
            what = (
                f"the commit `{commit}`"
                if (url, commit) == entry.unreachable
                else f"{entry.named} leads to the commit `{commit}`, which"
            )
            where = f"from `{url}`" if url else "(`.gitmodules` gives its submodule no URL)"
            message = (
                f"{what} can't be fetched {where}, and no earlier fetch kept it: check the "
                "URL and the commit, and that git can reach the remote (with --offline, "
                "nothing is fetched)"
            )
            yield context.diagnostic("REMOTE_UNREACHABLE", message, entry.at)
        if not unreachable and entry.reached is not None:
            yield from _invalid(context, entry, entry.reached)


def _ancestor(context: Context, member: Member, declaration: Declaration) -> Iterator[Diagnostic]:
    """`COMMIT_NOT_ANCESTOR`, in the repository that holds the declaring file: the declared
    commit is an ancestor of the one the declaration is in, or in the working tree of HEAD."""
    commit = declaration.declared.commit
    holder = member.reader.repo
    assert commit is not None and holder is not None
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


def related(context: Context, found: list[Diagnostic], judged: set[Diagnostic]) -> list[Diagnostic]:
    """This pass's diagnostics, `found`, where each `MUST` in the files of an analysis from a
    commit that its judgment on its own doesn't find (`judged`) has, as related places, the
    entries in the stack's own tree that lead to that analysis's tree."""
    stack = context.stack
    beyond = _Beyond(stack)
    leading: dict[str | None, list[Location]] = {}
    for entry in entries(context):
        if entry.file.commit != stack.root.commit or entry.reached is None:
            continue
        for commit in {identity.commit for identity in beyond.through(entry.reached)}:
            if commit != stack.root.commit and entry.at not in leading.setdefault(commit, []):
                leading[commit].append(entry.at)
    placed = []
    for diagnostic in found:
        lead = leading.get(diagnostic.location.commit, [])
        if diagnostic.level == "error" and lead and diagnostic not in judged:
            diagnostic = replace(diagnostic, related=(*diagnostic.related, *lead))
        placed.append(diagnostic)
    return placed


class _Beyond:
    """What each analysis of a stack leads to, through what its file writes, in the order it
    writes it."""

    def __init__(self, stack: Stack) -> None:
        self.stack = stack
        self._leads: dict[Identity, dict[Identity, None]] = {}
        self._unreachable: dict[Identity, list[tuple[str | None, str]]] = {}
        for member in stack.analyses.values():
            leads = self._leads.setdefault(member.identity, {})
            missed = self._unreachable.setdefault(member.identity, [])
            for declaration in member.declarations.values():
                if declaration.reached is not None:
                    leads[declaration.reached] = None
                if declaration.unreachable is not None:
                    missed.append(declaration.unreachable)
        for resolution in stack.resolutions:
            for hop in resolution.hops:
                if hop.reached is not None:
                    self._leads[resolution.file][hop.reached] = None
                if hop.unreachable is not None:
                    self._unreachable[resolution.file].append(hop.unreachable)

    def through(self, start: Identity) -> list[Identity]:
        """The analysis `start`, and every analysis it leads to through theirs."""
        found: list[Identity] = []
        todo = [start]
        while todo:
            identity = todo.pop()
            if identity not in found and identity in self.stack.analyses:
                found.append(identity)
                todo.extend(self._leads.get(identity, ()))
        return found

    def unreachable(self, entry: Entry) -> list[tuple[str | None, str]]:
        """The URLs and commits that can't be got on the way through `entry`: its own, and
        those of what every analysis it leads to writes."""
        found = [] if entry.unreachable is None else [entry.unreachable]
        for identity in [] if entry.reached is None else self.through(entry.reached):
            for missed in self._unreachable.get(identity, ()):
                if missed not in found:
                    found.append(missed)
        return found


def _invalid(context: Context, entry: Entry, reached: Identity) -> Iterator[Diagnostic]:
    """`DECLARED_ANALYSIS_INVALID` at `entry`, with each `MUST` broken at its commit as a
    related place, and each of those `MUST`s at its place. A `MUST` only this pass finds in the
    analysis's files adds no `DECLARED_ANALYSIS_INVALID` (`related`)."""
    broken = _judged(context, context.stack.analyses[reached])
    if broken:
        codes = ", ".join(sorted({diagnostic.code for diagnostic in broken}))
        message = (
            f"{entry.named} names an analysis that isn't valid at its commit: it breaks "
            f"{codes}, each reported at its place in that commit's files"
        )
        places = [diagnostic.location for diagnostic in broken]
        yield context.diagnostic("DECLARED_ANALYSIS_INVALID", message, entry.at, places)
        yield from broken


def _judged(context: Context, member: Member) -> tuple[Diagnostic, ...] | None:
    """The `MUST`s broken in the analysis from a commit `member`, validated on its own at its
    commit: in the stack of the root of its repository and its own file. None where that isn't
    checked: where its file breaks `UNSUPPORTED_SPEC_VERSION`.

    Kept in the cache by the commit, unless the verdict rests on more than the files of the
    commits read: on a `COMMIT_NOT_FOUND`, which the local repository can come to have, or on a
    commit that couldn't be got, which a later fetch can get."""
    # Judged on its own, not by the MUSTs broken in its files under this stack.
    from astra._internal.analysis.validate import (
        validate,  # it runs these rules, so it is imported when used
    )

    identity = member.identity
    version = importlib.metadata.version("astra-tools")
    key = json.dumps([version, context.catalogue.version, identity.folder, identity.commit])
    kept = cache.get("validity", key)
    if kept is not None:
        return tuple(_diagnostic(data) for data in json.loads(kept))
    reader = member.reader
    assert isinstance(reader, CommitReader)
    report = validate(reader, identity.folder, reader.remotes)
    if any(
        d.code == "UNSUPPORTED_SPEC_VERSION"
        and (d.location.file, d.location.commit) == (member.file, identity.commit)
        for d in report.diagnostics
    ):
        return None
    broken = tuple(d for d in report.diagnostics if d.level == "error")
    fixed = not reader.remotes.missed and all(d.code != "COMMIT_NOT_FOUND" for d in broken)
    if fixed:
        cache.put("validity", key, json.dumps(to_json(broken)).encode())
    return broken


def _diagnostic(data: dict[str, Any]) -> Diagnostic:
    """A diagnostic kept in the cache, as `to_json` wrote it."""
    related = tuple(Location(**location) for location in data["related"])
    location = Location(**data["location"])
    return Diagnostic(data["code"], data["level"], data["message"], location, related)
