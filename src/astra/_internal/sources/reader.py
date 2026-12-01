"""Readers: where an analysis's bytes come from.

A path is tidied (`sources.paths`) and relative to the reader's top, with `/` between folders,
and "" for the top. It names the entry at exactly that path: each of its names is
found in its folder's listing, so `data/A.csv` never names `data/a.csv`, even where the file
system ignores case. A symlink is an entry, and is never followed: at a path it is neither a
file nor a folder, and a path through a symlinked folder names nothing.

In the working tree, a folder that holds a `.git` of its own, a checked-out submodule, is a
gitlink, whose entries are read on disk. At a commit, a gitlink is an entry, and a path through
one names nothing: what the submodule holds is no part of the commit's tree.
"""

from __future__ import annotations

import errno
import os
import posixpath
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Protocol

from astra._internal.sources.git import Objects, Repository
from astra._internal.sources.remote import Remotes
from astra.errors import NoAnalysisError

Kind = Literal["file", "folder", "symlink", "gitlink"]


@dataclass(frozen=True)
class Entry:
    """What is at a path."""

    kind: Kind
    target: str | None = None  # a symlink's target, as it is written; never followed


class Reader(Protocol):
    """Where an analysis is read from."""

    @property
    def repo(self) -> Repository | None:
        """The repository read, if any."""
        ...

    def read(self, path: str, limit: int | None = None) -> bytes:
        """The bytes of the file at `path`, or its first `limit`; raises OSError where there
        is none."""
        ...

    def stat(self, path: str) -> Entry | None:
        """What is at `path`; None if nothing is."""
        ...

    def follow(self, path: str) -> Path | None:
        """The file on disk that what is at `path` leads to, as the operating system follows
        it, through any link; None where it leads to no file, and for a tree that isn't on
        disk. Nothing else follows a link: only a stand-in asks, for the content it stands
        for."""
        ...

    def tracked(self, paths: Collection[str]) -> frozenset[str]:
        """Those of `paths` that are tracked in the repository read: in the working tree, in its
        index; at a commit, in that commit's tree; either way reached through no gitlink."""
        ...


def analysis_below(reader: Reader, folder: str, path: str) -> str | None:
    """The folder below `folder`, on the way to `path`, a tidied path from it, that holds an
    `astra.yaml` file of its own, the outermost; None where none does."""
    parts = path.split("/")[:-1]
    for count in range(1, len(parts) + 1):
        inner = posixpath.join(folder, *parts[:count])
        entry = reader.stat(posixpath.join(inner, "astra.yaml"))
        if entry is not None and entry.kind == "file":
            return inner
    return None


def in_gitlink(reader: Reader, folder: str) -> bool:
    """Whether the tidied `folder`, or a folder on the way to it, is a gitlink, and so in
    another repository: in the working tree, a folder that holds a `.git` of its own; at a
    commit, an entry of mode 160000."""
    parts = folder.split("/") if folder else []
    for count in range(1, len(parts) + 1):
        entry = reader.stat("/".join(parts[:count]))
        if entry is not None and entry.kind == "gitlink":
            return True
    return False


@dataclass(frozen=True)
class WorktreeReader:
    """The working tree, on disk: the root, and analyses reached by `path` alone. A reader
    lists each folder once, so it reads the tree as it is while one question is answered."""

    top: Path  # the top of the repository's working tree, or the analysis's folder without one
    repo: Repository | None
    _listed: dict[str, dict[str, Kind] | None] = field(
        init=False, default_factory=dict, compare=False, repr=False
    )

    def read(self, path: str, limit: int | None = None) -> bytes:
        with open(self.top / path, "rb") as file:
            return file.read(-1 if limit is None else limit)

    def stat(self, path: str) -> Entry | None:
        if path == "":
            return Entry("folder")
        folder, _, name = path.rpartition("/")
        entries = self._entries(folder)
        kind = None if entries is None else entries.get(name)
        if kind == "symlink":
            return Entry(kind, os.readlink(self.top / path))
        return None if kind is None else Entry(kind)

    def follow(self, path: str) -> Path | None:
        file = (self.top / path).resolve()
        return file if file.is_file() else None

    def tracked(self, paths: Collection[str]) -> frozenset[str]:
        return frozenset() if self.repo is None else self.repo.tracked(paths)

    def _entries(self, folder: str) -> dict[str, Kind] | None:
        """The kind of each entry of `folder`, by name; None where `folder` names no folder or
        gitlink, or goes through a symlink."""
        if folder not in self._listed:
            self._listed[folder] = self._scan(folder)
        return self._listed[folder]

    def _scan(self, folder: str) -> dict[str, Kind] | None:
        found = self.stat(folder) if folder else Entry("folder")
        if found is None or found.kind not in ("folder", "gitlink"):
            return None
        entries: dict[str, Kind] = {}
        with os.scandir(self.top / folder) as scan:
            for entry in scan:
                if entry.is_symlink():
                    entries[entry.name] = "symlink"
                elif entry.is_dir(follow_symlinks=False):
                    gitlink = os.path.lexists(os.path.join(entry.path, ".git"))
                    entries[entry.name] = "gitlink" if gitlink else "folder"
                elif entry.is_file(follow_symlinks=False):
                    entries[entry.name] = "file"
        return entries


_TREE, _GITLINK, _SYMLINK = "40000", "160000", "120000"
"""The modes of a tree's entries that aren't files (`100644` and `100755` are)."""

_KINDS: Mapping[str, Kind] = MappingProxyType(
    {_TREE: "folder", _GITLINK: "gitlink", _SYMLINK: "symlink"}
)


def worktree(path: str | os.PathLike[str] | None) -> tuple[Reader, str]:
    """The reader of the working tree that holds the folder `path`, the current folder by
    default, and that folder's path in it, as the folder a command was given. The analysis is
    the one at the reader's top, "": inside a git repository, the top of its working tree, from
    any folder of it, whether or not that holds an `astra.yaml`; outside one, the folder itself,
    which must hold its `astra.yaml`. Raises NoAnalysisError where `path` isn't a folder, and,
    outside a repository, where it holds no `astra.yaml` file."""
    folder = Path.cwd() if path is None else Path(path)
    if not folder.is_dir():
        raise NoAnalysisError(f"{folder} isn't a folder: give a folder of an analysis")
    repo = Repository.discover(folder)
    if repo is not None:
        asked = "/".join(folder.resolve().relative_to(repo.top).parts)
        return WorktreeReader(repo.top, repo), asked
    # Outside a repository, the analysis is the one in the folder, and a path is from it.
    reader = WorktreeReader(folder, None)
    entry = reader.stat("astra.yaml")
    if entry is None or entry.kind != "file":  # a symlink isn't one
        raise NoAnalysisError(f"{folder} has no astra.yaml file: give the folder of an analysis")
    return reader, ""


@dataclass(frozen=True)
class _Found:
    """An entry, and the reader of the commit whose tree holds it."""

    reader: CommitReader
    path: str  # from the top of that commit's tree
    mode: str
    oid: str


class CommitReader:
    """A commit, read through one long-lived `git cat-file --batch`, and never checked out:
    analyses from a commit, local or from a remote. Each file is the blob git stores, and a
    path through a gitlink names nothing."""

    def __init__(self, repo: Repository, commit: str, url: str | None, remotes: Remotes) -> None:
        self.repo = repo  # the local repository, or the store of `url`
        self.commit = commit
        self.url = url  # the remote the commit was got from; None for a local one
        self._objects = Objects(repo, lazy=not remotes.offline)
        self._top: _Found | None = None
        self._trees: dict[str, Mapping[str, tuple[str, str]]] = {}

    def read(self, path: str, limit: int | None = None) -> bytes:
        found = self._walk(path)
        if found is None or not found.mode.startswith("100"):
            raise FileNotFoundError(errno.ENOENT, f"no file at {path} in {self.commit}", path)
        return found.reader._blob(found.oid, path)[:limit]

    def stat(self, path: str) -> Entry | None:
        found = self._walk(path)
        if found is None:
            return None
        kind = _KINDS.get(found.mode, "file")
        if kind == "symlink":
            return Entry(kind, os.fsdecode(found.reader._blob(found.oid, path)))
        return Entry(kind)

    def follow(self, path: str) -> Path | None:
        return None  # a commit's tree isn't on disk, and a tool's store is the tool's to read

    def tracked(self, paths: Collection[str]) -> frozenset[str]:
        def kept(path: str) -> bool:
            found = self._walk(path)
            return found is not None and found.mode[:3] in ("100", "120")

        return frozenset(path for path in paths if kept(path))

    def _walk(self, path: str) -> _Found | None:
        """The entry at `path`; None where nothing is there."""
        found = self._root()
        for segment in path.split("/") if path else ():
            if found.mode != _TREE:
                return None
            entry = found.reader._tree(found.oid).get(segment)
            if entry is None:
                return None
            found = _Found(found.reader, f"{found.path}/{segment}".lstrip("/"), *entry)
        return found

    def _root(self) -> _Found:
        """The top of the commit's tree."""
        if self._top is None:
            found = self._objects.read(self.commit)
            if found is None or found[0] != "commit":
                message = f"{self.repo.top} has no commit {self.commit}"
                raise FileNotFoundError(errno.ENOENT, message)
            tree = found[1].split(b"\n", 1)[0].removeprefix(b"tree ").decode("ascii")
            self._top = _Found(self, "", _TREE, tree)
        return self._top

    def _tree(self, oid: str) -> Mapping[str, tuple[str, str]]:
        if oid not in self._trees:
            self._trees[oid] = self._objects.tree(oid)
        return self._trees[oid]

    def _blob(self, oid: str, path: str) -> bytes:
        found = self._objects.read(oid)
        if found is None:
            message = (
                f"{path} at {self.commit} isn't kept in the cache: validate without --offline "
                "to fetch it"
            )
            raise FileNotFoundError(errno.ENOENT, message, path)
        return found[1]


def read_at(reader: Reader) -> tuple[str | None, str | None]:
    """The commit `reader` reads at, and the remote it was got from, if any: None each for the
    working tree."""
    return (reader.commit, reader.url) if isinstance(reader, CommitReader) else (None, None)
