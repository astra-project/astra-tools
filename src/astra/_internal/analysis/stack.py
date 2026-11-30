"""Binding: the analysis stack, each file read once, with every address resolved.

An analysis is known by its identity: its folder, from the top of the repository it is read
in, and the commit it is read at, or None for the working tree. An analysis is a repository's:
`bind` reads every `astra.yaml` of the repository of the one asked for (Rules *stack*), which
are the one at its top and the one of each folder an address can reach from there by folders'
names: real directories whose names are ids, outside each analysis's `results/`, into no
other repository. With them it reads:

- what each entry of their `analyses` declares: a `path` alone in the tree its file is read in,
  with a `commit` at that commit of the repository that holds the file or, in a file read from
  a remote, of that remote, and a `url` at the top of that repository, from its store in the
  cache (`sources.remote`);
- the `astra.yaml` of each folder above the analysis asked for and above each analysis a
  declaration names, which a folder whose name is no id may hold;
- every analysis of each other tree one of those, or one of their addresses, leads into;

and so on from each file read. An address leads, id by id, from the folder of the file that
writes it: by the alias of that id the folder's file declares, or else into the child folder of
that name, a real directory, never a symlink (Elements *namespaces*). A path or an id that
meets a gitlink goes on in the submodule at the commit the gitlink records: in the working
tree, the gitlink HEAD has, whatever the checkout holds; a folder with a repository of its own
that HEAD has no gitlink for is outside the repository. Everything read through a `commit`, a
`url` or a gitlink is read at a commit (`CommitReader`), and is another tree than the one that
leads to it.

Each file is loaded (`load`) and checked by the contract (`contract`); one that breaks a parse
or schema rule, or `UNSUPPORTED_SPEC_VERSION`, isn't a valid document, nothing it writes is
followed and its analysis is undetermined. Inside an analysis read at a commit, each
diagnostic's location carries the commit, and the URL it was got from.

Each declaration and each address keeps what it reached, or why it reached nothing. An address
resolves to an element, an analysis's identity, a kind and an id, or to nothing. A switch is an
element of its own kind, and its addresses, its `switch` and its cases by option, are also kept
by switch (`Stack.switches`; Elements *switch*). Binding reports nothing about addresses or
declarations: the rules do (`rules`).
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal

from astra._internal.documents import document
from astra._internal.documents.catalogue import Catalogue, json_pointer
from astra._internal.documents.contract import Contract
from astra._internal.documents.document import Analysis, AnalysisDeclaration
from astra._internal.documents.grammar import (
    Address,
    fold,
    is_id,
    parse_address,
    parse_option_reference,
    parse_reference,
)
from astra._internal.documents.load import Document, ParseError, load_yaml
from astra._internal.sources import paths
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import CommitReader, Reader, UnreachableError, read_at
from astra._internal.sources.remote import Remotes
from astra.model.diagnostic import Diagnostic, Location

Pointer = tuple[str | int, ...]

RESERVED = ("results", ".astra")
"""The folders of an analysis that belong to runners, under any case of their ASCII letters
(`RESERVED_PATH`)."""


def reserved(name: str) -> bool:
    """Whether `name`, a folder's directly below an analysis's, is one of `RESERVED`."""
    return fold(name) in RESERVED


@dataclass(frozen=True)
class Identity:
    """What an analysis, or a folder on the way to one, is known by: its folder, as a path from
    the top of the repository it is read in ("" for the top), and the commit it is read at,
    None for the working tree. Folders with one commit are in one tree."""

    folder: str
    commit: str | None = None

    @property
    def top(self) -> Identity:
        """The top of its tree: the root of its repository, where its universes are."""
        return Identity("", self.commit)

    def __str__(self) -> str:
        folder = self.folder or "."
        return folder if self.commit is None else f"{folder} at {self.commit}"


Outcome = Literal["reached", "invalid", "outside", "missing", "absent", "unreachable", "reserved"]
"""What a declaration, or an id of an address, reached:

- `reached`: a folder; for a declaration, one whose `astra.yaml` is a valid document;
- `invalid`: an analysis whose file isn't one, so undetermined;
- `outside`: nothing, since it goes above the top of its repository, or into a repository that
  no committed gitlink leads to (`DECLARATION_OUTSIDE_REPOSITORY`);
- `missing`: nothing, since no folder is there or, for a declaration, it holds no `astra.yaml`
  file, reached through no symlink (`MISSING_DECLARED_ANALYSIS`, `UNRESOLVED_ADDRESS`);
- `absent`: nothing, since the repository that holds the declaring file hasn't its `commit`
  (`COMMIT_NOT_FOUND`);
- `unreachable`: nothing, since a commit it is read at can't be got from its remote
  (`REMOTE_UNREACHABLE`);
- `reserved`: nothing, since an id names an analysis's `results` folder (`RESERVED_PATH`).

Every outcome but `reached` leaves what lies beyond undetermined.
"""


@dataclass(frozen=True)
class Declaration:
    """An entry of an analysis's `analyses`, an alias in its file, and what it reached."""

    owner: Identity  # the analysis whose file declares it
    id: str
    declared: AnalysisDeclaration
    outcome: Outcome
    folder: str | None = None  # the folder its `path` names, tidied; None above the top
    reached: Identity | None = None  # set where the outcome is `reached` or `invalid`
    snapshot: bool = False  # it leaves its file's tree: by a `commit`, a `url` or a gitlink
    unreachable: tuple[str | None, str] | None = None  # the URL and commit that can't be got
    reserved: str | None = None  # the `results` or `.astra` of an analysis that its `path` is,
    # or lies inside, in the tree it is read in, as a path from that tree's top


@dataclass(frozen=True)
class Hop:
    """One id of an address before its last, and where it leads from the folder before it."""

    id: str
    outcome: Outcome
    declaration: Declaration | None = None  # the alias it names; None for a child folder
    reached: Identity | None = None  # the folder it leads to, which may hold no `astra.yaml`
    snapshot: bool = False  # it leaves the tree of the folder before it (`Declaration.snapshot`)
    unreachable: tuple[str | None, str] | None = None  # the URL and commit that can't be got


@dataclass(frozen=True)
class Shadow:
    """An alias whose name collides with a child folder's of its file's folder, one that holds
    or leads to an analysis, where the two don't name one folder of one tree (Rules
    `AMBIGUOUS_ID`)."""

    owner: Identity  # the analysis whose file declares the alias
    id: str
    folder: str  # the child folder's name, as it is spelled


@dataclass(frozen=True)
class Mount:
    """A gitlink the stack crosses: the top of the submodule it records, and the first place, a
    file and a pointer into it, that leads through it."""

    root: Identity
    file: Identity
    pointer: Pointer


@dataclass(frozen=True)
class Member:
    """One analysis of the stack, as read."""

    identity: Identity
    reader: Reader  # what it is read through, its folder a path from the reader's top
    file: str  # its astra.yaml, as a Location's `file` names it
    document: Document | None  # None where the file breaks a parse rule
    analysis: Analysis | None  # None where the file isn't a valid document
    declarations: Mapping[str, Declaration]  # by id; none where `analysis` is None
    url: str | None = None  # the remote its commit was got from, if any


Kind = Literal["input", "output", "switch", "decision", "universe"]
"""An element's kind. A switch is an entry of `outputs` (Elements *switch*), but never of kind
`output`, as an import is never of kind `universe`: what wants a result, a record or a place
meets no switch, and each field that takes an output takes a switch too (`TAKES`)."""


@dataclass(frozen=True)
class Element:
    """An element an address resolves to: an analysis, known by its identity, a kind and an id.
    Two addresses that resolve to one Element are two spellings of it. A universe's analysis is
    the root of its repository, the only one that has any."""

    analysis: Identity
    kind: Kind
    id: str


Field = Literal[
    "inputs",
    "decisions",
    "switch",
    "case",
    "requires",
    "incompatible_with",
    "selection",
    "artifact",
    "import",
]
"""Where an address is written: `Output.inputs`; `Output.decisions`; `switch`,
a switch's `switch`; `case`, a value of a switch's `cases`; `Option.requires` and
`Option.incompatible_with`; a key of `Universe.decisions` (`selection`); `Evidence.artifact`;
and an import's `analysis` then `.` and its `universe`."""

TAKES: Mapping[Field, tuple[Kind, ...]] = MappingProxyType(
    {
        "inputs": ("input", "output", "switch"),  # an id two kinds share names nothing
        "decisions": ("decision",),
        "switch": ("decision",),
        "case": ("input", "output", "switch"),
        "requires": ("decision",),
        "incompatible_with": ("decision",),
        "selection": ("decision",),
        "artifact": ("output", "switch"),
        "import": ("universe",),
    }
)
"""The kinds of element each field's address resolves to (Rules `UNRESOLVED_ADDRESS`). An
address whose id is an element of more than one of them, as an input and an output or a switch
sharing an id (`AMBIGUOUS_ID`), names nothing."""


@dataclass(frozen=True)
class Resolution:
    """One address as written, and what it resolves to."""

    file: Identity  # the analysis whose astra.yaml writes it, where it is read
    owner: Element | None  # the output, switch, decision or entry of `universes` it is written
    # in; None for evidence
    field: Field
    pointer: Pointer  # where it is written; for a key of Universe.decisions, the map
    key: str | None  # the key of Universe.decisions; otherwise None
    written: str  # the value as written; for an import, `analysis.universe`
    address: Address  # without a pin or an option
    pin: str | None  # a reference's pin
    option: str | None  # the option a constraint or a selection names or, for a case, the option
    # it is keyed by
    hops: tuple[Hop, ...]  # its ids before the last, as far as they lead somewhere: only the
    # last may have reached nothing
    element: Element | None  # None where it names nothing
    undetermined: bool  # it goes through an analysis that is undetermined, or a hop that breaks
    # a rule of its own

    @property
    def snapshot(self) -> bool:
        """Whether it leaves its file's tree, as far as it leads: what it names is read at a
        commit (Elements *analysis from a commit*)."""
        return any(hop.snapshot for hop in self.hops)


@dataclass(frozen=True)
class Switch:
    """A switch's addresses as resolved (Elements *switch*): its `switch`, and its `cases` by
    option."""

    decision: Resolution  # field "switch"
    cases: Mapping[str, Resolution]  # field "case", by the option id each is keyed by


@dataclass(frozen=True)
class Stack:
    """Every analysis of the repository of the one asked for, and every analysis of each tree
    they lead into, directly or through others (Rules *stack*)."""

    root: Identity  # the top of the repository, whose `universes` are the repository's: a
    # member only where it holds an `astra.yaml` file
    start: Identity  # the analysis asked for: the root, or one below it
    analyses: Mapping[Identity, Member]  # the repository's own by folder, the root first, then
    # those of other trees in the order they were reached
    resolutions: tuple[Resolution, ...]  # every address of every valid file
    switches: Mapping[Element, Switch]  # every switch of every valid file, as `resolutions`
    # orders them
    mounts: Mapping[tuple[str | None, str], Mount]  # each gitlink crossed, by the commit of the
    # tree that holds it and its path there
    shadows: tuple[Shadow, ...] = ()  # each alias that hides a folder leading to an analysis

    def analysis(self, identity: Identity) -> Analysis:
        """The content of `identity`'s file, which is a valid document: every analysis an
        address resolves into is one."""
        analysis = self.analyses[identity].analysis
        assert analysis is not None
        return analysis

    def universes(self, commit: str | None) -> Mapping[str, document.Universe] | None:
        """The `universes` of the repository read at `commit`, its root's (Elements
        *universe*); None where they are undetermined: its top holds no valid `astra.yaml`."""
        member = self.analyses.get(Identity("", commit))
        return None if member is None or member.analysis is None else member.analysis.universes

    def determined(self) -> Iterator[tuple[Member, Analysis]]:
        """Each analysis whose file is a valid document, with its content: those the validator
        layer checks."""
        for member in self.analyses.values():
            if member.analysis is not None:
                yield member, member.analysis

    def roots(self) -> Iterator[Identity]:
        """The root of each tree the stack reads in, whose file is a valid document: the
        working tree's, or the commit's asked for, first."""
        for member, _ in self.determined():
            if not member.identity.folder:
                yield member.identity

    def address(self, identity: Identity) -> str:
        """An analysis's address from the root of its repository: its folders, joined by dots
        (Elements *address*); "" for the root."""
        return identity.folder.replace("/", ".")

    def location(self, identity: Identity, pointer: Pointer, key: str | None = None) -> Location:
        """Where `pointer`, and its key `key`, are in `identity`'s astra.yaml."""
        member = self.analyses[identity]
        found = None if member.document is None else member.document.position(pointer, key)
        line, column = found or (None, None)
        commit, url = member.identity.commit, member.url
        return Location(member.file, json_pointer(pointer), line, column, key, commit, url)


@dataclass(frozen=True)
class _Place:
    """Where a folder is read: its identity, its reader, and the remote its commit was got
    from, if any."""

    identity: Identity
    reader: Reader
    url: str | None


@dataclass(frozen=True)
class _Stop:
    """Why a path, or an id, leads nowhere."""

    outcome: Outcome
    unreachable: tuple[str | None, str] | None = None


def bind(
    reader: Reader, start: str, catalogue: Catalogue | None = None, remotes: Remotes | None = None
) -> tuple[Stack | None, tuple[Diagnostic, ...]]:
    """The stack of the analysis in the folder `start` of `reader` ("" for its top), and the
    parse and schema diagnostics of its files. The stack is None where that analysis's file
    isn't a valid document, and where it is in no repository: nothing is followed then. Commits
    are got from remotes through `remotes`. Raises OSError where a file that is there can't be
    read."""
    catalogue = catalogue or Catalogue.load()
    binder = _Binder(reader, catalogue, remotes or Remotes())
    commit, url = read_at(reader)
    asked = _Place(Identity(start, commit), reader, url)
    if binder.read(asked).analysis is None or reader.repo is None:
        return None, tuple(binder.diagnostics)
    binder.above(asked)
    binder.run(asked)
    root = asked.identity.top

    def place(identity: Identity) -> tuple[bool, str]:
        """The repository's own by folder, then the others as they were reached (stable)."""
        own = identity.commit == root.commit
        return not own, identity.folder if own else ""

    ordered = sorted(binder.members, key=place)
    members = {
        identity: replace(
            binder.members[identity],
            declarations=binder.declared.get(identity, MappingProxyType({})),
        )
        for identity in ordered
    }
    resolutions = tuple(
        resolution for identity in members for resolution in binder.resolved.get(identity, ())
    )
    stack = Stack(
        root,
        asked.identity,
        MappingProxyType(members),
        resolutions,
        _switches(resolutions),
        MappingProxyType(binder.mounts),
        tuple(shadow for identity in members for shadow in binder.shadows(identity)),
    )
    return stack, tuple(binder.diagnostics)


class _Binder:
    """What one binding reads, each once: the files, the declarations and the addresses."""

    def __init__(self, reader: Reader, catalogue: Catalogue, remotes: Remotes) -> None:
        self.catalogue = catalogue
        self.contract = Contract.load(catalogue)
        self.remotes = remotes
        self.diagnostics: list[Diagnostic] = []
        self.members: dict[Identity, Member] = {}
        self.places: dict[Identity, _Place] = {}
        self.declared: dict[Identity, Mapping[str, Declaration]] = {}
        self.resolved: dict[Identity, tuple[Resolution, ...]] = {}
        self.mounts: dict[tuple[str | None, str], Mount] = {}
        self._fresh: list[Identity] = []  # read, with nothing they write followed yet
        self._trees: set[str | None] = set()  # the commits of the trees read whole
        self._readers: dict[tuple[Repository, str, str | None], CommitReader] = {}
        # The gitlinks of the working tree are HEAD's: a reader of its own, as what it crosses
        # into is mounted in the working tree.
        self.head: CommitReader | None = None
        if not isinstance(reader, CommitReader) and reader.repo is not None:
            head = reader.repo.head()
            if head is not None:
                self.head = CommitReader(reader.repo, head, None, remotes)

    def run(self, asked: _Place) -> None:
        """Read every analysis of `asked`'s repository, then follow what each file read writes,
        and read every analysis of each tree that leads into, until none is left. The
        repository's own are followed by folder, so that what is read, and in what order,
        doesn't turn on which of them was asked for."""
        self._whole(asked)
        self._fresh.sort(key=lambda identity: identity.folder)
        while self._fresh:
            identity = self._fresh.pop(0)
            self._whole(self.places[identity])
            analysis = self.members[identity].analysis
            if analysis is not None:
                self.declarations(identity)
                self.resolved[identity] = tuple(self._resolutions(identity, analysis))

    def read(self, place: _Place) -> Member:
        """The analysis at `place`, whose folder holds an `astra.yaml` file, read if it wasn't."""
        identity = place.identity
        if identity not in self.members:
            file = posixpath.join(identity.folder, "astra.yaml")
            found: tuple[Diagnostic, ...]
            try:
                loaded: Document | None = load_yaml(place.reader.read(file))
            except ParseError as error:
                at = Location(file, "", error.line, error.column)
                loaded, found = None, (self.catalogue.diagnostic(error.code, error.message, at),)
            else:
                assert loaded is not None
                found = self.contract.check_analysis(loaded, file)
            self.diagnostics.extend(
                replace(d, location=replace(d.location, commit=identity.commit, url=place.url))
                for d in found
            )
            analysis = None if found or loaded is None else Analysis.from_json(loaded.value)
            self.members[identity] = Member(
                identity, place.reader, file, loaded, analysis, MappingProxyType({}), place.url
            )
            self.places[identity] = place
            self._fresh.append(identity)
        return self.members[identity]

    def include(self, place: _Place) -> Member | None:
        """The analysis at `place`, read with those of the folders above it in its tree (Rules
        *stack*); None where its folder holds no `astra.yaml` file."""
        if place.identity in self.members:
            return self.members[place.identity]
        if not _holds_a_file(place):
            return None
        member = self.read(place)
        self.above(place)
        return member

    def above(self, place: _Place) -> None:
        """Read the analysis of each folder above `place`'s in its tree, up to its top."""
        folder = place.identity.folder
        while folder:
            folder = posixpath.dirname(folder)
            above = _Place(Identity(folder, place.identity.commit), place.reader, place.url)
            if above.identity not in self.members and _holds_a_file(above):
                self.read(above)

    def _whole(self, member: _Place) -> None:
        """Read every analysis of the tree `member` is in, once for each tree (Rules *stack*)."""
        commit = member.identity.commit
        if commit not in self._trees:
            self._trees.add(commit)
            for place in self._below(_Place(member.identity.top, member.reader, member.url)):
                self.read(place)

    def _below(self, place: _Place, *, cross: bool = False) -> Iterator[_Place]:
        """Each folder holding an `astra.yaml` file that an address can reach from the folder at
        `place` by folders' names, itself included, in the names' order: through real
        directories whose names are ids, and not into the `results` of a folder that holds an
        analysis. A gitlink is another repository's: it is gone through only where `cross`, at
        the commit it records."""
        held = _holds_a_file(place)
        if held:
            yield place
        reader, folder = place.reader, place.identity.folder
        top = _Place(place.identity.top, reader, place.url)
        for name in sorted(reader.names(folder)):
            if not is_id(name) or (held and reserved(name)):
                continue
            child = posixpath.join(folder, name)
            entry = reader.stat(child)
            gitlink = entry is not None and entry.kind == "gitlink"
            if self.head is not None and not isinstance(reader, CommitReader):
                gitlink = gitlink or self.head.gitlink(child)
            if gitlink:
                inside = self._enter(top, child, None) if cross else None
                if isinstance(inside, _Place):
                    yield from self._below(inside, cross=True)
            elif entry is not None and entry.kind == "folder":
                within = _Place(Identity(child, place.identity.commit), reader, place.url)
                yield from self._below(within, cross=cross)

    def declarations(self, identity: Identity) -> Mapping[str, Declaration]:
        """What each entry of the `analyses` of `identity`'s file, a valid document, reached."""
        if identity not in self.declared:
            analysis = self.members[identity].analysis
            assert analysis is not None
            owner = self.places[identity]
            self.declared[identity] = MappingProxyType(
                {
                    id_: self._follow(owner, id_, declared)
                    for id_, declared in analysis.analyses.items()
                }
            )
        return self.declared[identity]

    def shadows(self, identity: Identity) -> Iterator[Shadow]:
        """Each alias of `identity`'s file whose name, ignoring the case of its ASCII letters, is
        that of a child folder of its folder, one that holds or leads to an analysis, a
        submodule's included, unless the alias is that very folder, as a `path` alone to it
        is."""
        owner, declared = self.places[identity], self.declared.get(identity, {})
        if not declared:
            return
        names = dict.fromkeys(owner.reader.names(identity.folder))
        if self.head is not None and not isinstance(owner.reader, CommitReader):
            # A gitlink of HEAD is a folder there, whatever the working tree holds of it.
            for name in self.head.names(identity.folder):
                if self.head.gitlink(posixpath.join(identity.folder, name)):
                    names[name] = None
        top = _Place(identity.top, owner.reader, owner.url)
        for id_, declaration in declared.items():
            for name in names:
                if fold(name) != fold(id_) or reserved(name) or not is_id(name):
                    continue
                child = posixpath.join(identity.folder, name)
                written = declaration.declared
                if written.commit is None and written.url is None and declaration.folder == child:
                    continue
                found = self._enter(top, child, None)
                if isinstance(found, _Place) and any(self._below(found, cross=True)):
                    yield Shadow(identity, id_, name)

    def _at(self, repo: Repository, commit: str, url: str | None) -> CommitReader:
        """The reader of `commit` in `repo`, got from `url`: one for each."""
        key = (repo, commit, url)
        if key not in self._readers:
            self._readers[key] = CommitReader(repo, commit, url, self.remotes)
        return self._readers[key]

    def _follow(self, owner: _Place, id_: str, declared: AnalysisDeclaration) -> Declaration:
        """What a declaration of `owner`'s file reaches: by `path` alone, in the tree `owner` is
        read in; with a `commit`, the `path` at that commit, in the repository that holds the
        declaring file or, in a file read from a remote, from that remote; with a `url`, the top
        of that repository at its commit. A path that crosses a gitlink is read in the
        submodule's repository, at the commit the gitlink records."""
        commit, at = declared.commit, (owner.identity, ("analyses", id_))
        snapshot = commit is not None
        kept: str | None = None

        def stop(
            outcome: Outcome,
            folder: str | None,
            unreachable: tuple[str | None, str] | None = None,
            crossed: bool = False,
        ) -> Declaration:
            return Declaration(
                owner.identity, id_, declared, outcome, folder, None, snapshot or crossed,
                unreachable, kept,
            )  # fmt: skip

        folder: str | None
        if declared.url is not None:
            assert commit is not None  # URL_WITHOUT_COMMIT is the schema's
            folder, repo = "", self.remotes.get(declared.url, commit)
            if repo is None:
                return stop("unreachable", folder, (declared.url, commit))
            top = _Place(Identity("", commit), self._at(repo, commit, declared.url), declared.url)
        else:
            assert declared.path is not None  # INVALID_DECLARATION_SOURCE is the schema's
            folder = paths.join(owner.identity.folder, declared.path)
            if commit is None:
                top = _Place(owner.identity.top, owner.reader, owner.url)
            elif owner.url is None:  # a file not read from a remote: its own repository's commit
                holder = owner.reader.repo
                assert holder is not None  # NOT_IN_REPOSITORY
                if not holder.has_commit(commit):
                    return stop("absent", folder)
                top = _Place(Identity("", commit), self._at(holder, commit, None), None)
            else:
                repo = self.remotes.get(owner.url, commit)
                if repo is None:
                    return stop("unreachable", folder, (owner.url, commit))
                top = _Place(Identity("", commit), self._at(repo, commit, owner.url), owner.url)
        if folder is None:
            return stop("outside", None)
        kept = self._kept(top, folder)
        found = self._enter(top, folder, at)
        if isinstance(found, _Stop):
            crossed = found.outcome == "unreachable"  # a gitlink's commit
            return stop(found.outcome, folder, found.unreachable, crossed)
        snapshot = snapshot or found.identity.commit != owner.identity.commit
        member = self.include(found)
        if member is None:
            return stop("missing", folder)
        outcome: Outcome = "reached" if member.analysis is not None else "invalid"
        return Declaration(
            owner.identity, id_, declared, outcome, folder, found.identity, snapshot, None, kept
        )

    def _kept(self, top: _Place, folder: str) -> str | None:
        """The folder that `folder`, a tidied path from the top of the tree `top` is the top of,
        is or lies inside, which is the `results` or `.astra` of a folder holding an
        `astra.yaml` file, in the tree each is read in; None where there is none."""
        segments = folder.split("/")
        for count, name in enumerate(segments):
            if reserved(name):
                above = self._enter(top, "/".join(segments[:count]), None)
                if isinstance(above, _Place) and _holds_a_file(above):
                    return "/".join(segments[: count + 1])
        return None

    def _enter(
        self, top: _Place, folder: str, at: tuple[Identity, Pointer] | None
    ) -> _Place | _Stop:
        """The folder at `folder`, a tidied path from the top of the tree `top` is the top of:
        each of its names a real directory or, at a commit, a tree, and through each gitlink on
        the way, at the commit it records. `at` is the place that leads there, None for a look
        that leads nowhere."""
        reader = top.reader
        if isinstance(reader, CommitReader):
            return self._inside(reader, folder, at)
        prefix = ""
        for segment in folder.split("/") if folder else ():
            prefix = posixpath.join(prefix, segment)
            if self.head is not None and self.head.gitlink(prefix):
                return self._inside(self.head, folder, at)
            entry = reader.stat(prefix)
            if entry is None or entry.kind not in ("folder", "gitlink"):
                return _Stop("missing")
            if entry.kind == "gitlink":  # a repository HEAD has no gitlink for
                return _Stop("outside")
        return _Place(Identity(folder, top.identity.commit), reader, top.url)

    def _inside(
        self, reader: CommitReader, folder: str, at: tuple[Identity, Pointer] | None
    ) -> _Place | _Stop:
        """The folder at `folder` in the tree `reader` reads, through any gitlink."""
        try:
            found = reader.enter(folder)
        except UnreachableError as error:
            return _Stop("unreachable", (error.url, error.commit))
        if found is None:
            return _Stop("missing")
        inner, path = found
        crossed = inner
        while at is not None and crossed.mount is not None:
            # each gitlink crossed, in the tree that holds it
            root = Identity("", crossed.commit)
            crossed, mount = crossed.mount
            tree = None if crossed is self.head else crossed.commit
            self.mounts.setdefault((tree, mount), Mount(root, *at))
        return _Place(Identity(path, inner.commit), inner, inner.url)

    def _hop(self, current: _Place, id_: str, at: tuple[Identity, Pointer]) -> tuple[Hop, _Place]:
        """Where `id_` leads from the folder at `current`, and the place it leads to, which is
        `current` where it leads nowhere."""
        member = self.members.get(current.identity)
        if member is not None:
            if member.analysis is None:
                return Hop(id_, "invalid"), current
            declaration = self.declarations(current.identity).get(id_)
            if declaration is not None:
                reached = declaration.reached
                hop = Hop(
                    id_, declaration.outcome, declaration, reached, declaration.snapshot,
                    declaration.unreachable,
                )  # fmt: skip
                if declaration.outcome != "reached" or reached is None:
                    return hop, current
                return hop, self.places[reached]
            if reserved(id_):
                return Hop(id_, "reserved"), current
        child = posixpath.join(current.identity.folder, id_)
        top = _Place(current.identity.top, current.reader, current.url)
        found = self._enter(top, child, at)
        if isinstance(found, _Stop):
            crossed = found.outcome == "unreachable"
            return Hop(id_, found.outcome, None, None, crossed, found.unreachable), current
        self.include(found)
        crossed = found.identity.commit != current.identity.commit
        return Hop(id_, "reached", None, found.identity, crossed), found

    def _resolve(
        self, file: Identity, address: Address, kinds: Sequence[Kind], pointer: Pointer
    ) -> tuple[tuple[Hop, ...], Element | None, bool]:
        """The hops `address` makes from `file`'s folder, the element it resolves to, and whether
        that is undetermined. An id that is an element of more than one of `kinds` resolves to
        none, and so does one in a folder that holds no `astra.yaml`."""
        hops: list[Hop] = []
        current = self.places[file]
        for id_ in address.analysis:
            hop, current = self._hop(current, id_, (file, pointer))
            hops.append(hop)
            if hop.outcome != "reached":
                return tuple(hops), None, hop.outcome != "missing" or hop.declaration is not None
        member = self.members.get(current.identity)
        if member is None:  # a folder that only groups analyses declares nothing
            return tuple(hops), None, False
        if member.analysis is None:
            return tuple(hops), None, True
        found = [kind for kind in kinds if address.id in _elements(member.analysis, kind)]
        if current.identity.folder and "universe" in found:
            found.remove("universe")  # only the root of a repository has universes
        element = Element(current.identity, found[0], address.id) if len(found) == 1 else None
        return tuple(hops), element, False

    def _resolutions(self, file: Identity, analysis: Analysis) -> Iterator[Resolution]:
        """Every address `analysis`'s file writes, each resolved (`TAKES`)."""

        def resolve(
            owner: Element | None,
            field: Field,
            pointer: Pointer,
            written: str,
            address: Address,
            *,
            key: str | None = None,
            pin: str | None = None,
            option: str | None = None,
        ) -> Resolution:
            hops, element, undetermined = self._resolve(file, address, TAKES[field], pointer)
            if field == "import" and element is not None:
                if element.analysis.commit == file.commit:
                    element = None  # an import names another repository's universe
            return Resolution(
                file, owner, field, pointer, key, written, address, pin, option, hops, element,
                undetermined,
            )  # fmt: skip

        def constraints(
            owner: Element, field: Field, at: Pointer, written: Sequence[str]
        ) -> Iterator[Resolution]:
            for index, text in enumerate(written):
                reference = parse_option_reference(text)
                pointer = (*at, field, index)
                yield resolve(
                    owner, field, pointer, text, reference.decision, option=reference.option
                )

        for id_, output in analysis.outputs.items():
            at: Pointer = ("outputs", id_)
            if output.switch is not None:  # its `switch`, then its cases in the file's order
                owner = Element(file, "switch", id_)
                pointer = (*at, "switch")
                yield resolve(owner, "switch", pointer, output.switch, parse_address(output.switch))
                for option_id, text in output.cases.items():
                    reference = parse_reference(text)
                    pointer = (*at, "cases", option_id)
                    yield resolve(
                        owner, "case", pointer, text, reference.address, pin=reference.pin,
                        option=option_id,
                    )  # fmt: skip
                continue
            owner = Element(file, "output", id_)
            for index, text in enumerate(output.inputs):
                reference = parse_reference(text)
                pointer = (*at, "inputs", index)
                yield resolve(owner, "inputs", pointer, text, reference.address, pin=reference.pin)
            for index, text in enumerate(output.decisions):
                pointer = (*at, "decisions", index)
                yield resolve(owner, "decisions", pointer, text, parse_address(text))
        for id_, decision in analysis.decisions.items():
            owner = Element(file, "decision", id_)
            for option_id, option in decision.options.items():
                at = ("decisions", id_, "options", option_id)
                yield from constraints(owner, "requires", at, option.requires)
                yield from constraints(owner, "incompatible_with", at, option.incompatible_with)
        for id_, universe in analysis.universes.items():
            owner = Element(file, "universe", id_)
            if universe.analysis is not None and universe.universe is not None:
                written = f"{universe.analysis}.{universe.universe}"
                yield resolve(owner, "import", ("universes", id_), written, parse_address(written))
            for text, option_id in universe.decisions.items():
                pointer = ("universes", id_, "decisions")
                address = parse_address(text)
                yield resolve(
                    owner, "selection", pointer, text, address, key=text, option=option_id
                )
        insights = (("prior_insights", analysis.prior_insights), ("findings", analysis.findings))
        for group, entries in insights:
            for id_, insight in entries.items():
                for index, evidence in enumerate(insight.evidence):
                    if evidence.artifact is not None:
                        reference = parse_reference(evidence.artifact)
                        pointer = (group, id_, "evidence", index, "artifact")
                        yield resolve(
                            None, "artifact", pointer, evidence.artifact, reference.address,
                            pin=reference.pin,
                        )  # fmt: skip


def _holds_a_file(place: _Place) -> bool:
    """Whether the folder at `place` holds an `astra.yaml` file, which a symlink isn't."""
    entry = place.reader.stat(posixpath.join(place.identity.folder, "astra.yaml"))
    return entry is not None and entry.kind == "file"


def _switches(resolutions: Sequence[Resolution]) -> Mapping[Element, Switch]:
    """Each switch, with its `switch` and its cases as resolved: a switch's `switch` comes before
    its cases in `resolutions` (`_Binder._resolutions`)."""
    decisions: dict[Element, Resolution] = {}
    cases: dict[Element, dict[str, Resolution]] = {}
    for resolution in resolutions:
        owner, option = resolution.owner, resolution.option
        if resolution.field == "switch":
            assert owner is not None  # the switch it is written in
            decisions[owner], cases[owner] = resolution, {}
        elif resolution.field == "case":
            assert owner is not None and option is not None  # a case is keyed by an option
            cases[owner][option] = resolution
    return MappingProxyType(
        {owner: Switch(found, MappingProxyType(cases[owner])) for owner, found in decisions.items()}
    )


def _elements(analysis: Analysis, kind: Kind) -> Mapping[str, object]:
    if kind == "input":
        return analysis.inputs
    if kind == "output":
        return {id_: o for id_, o in analysis.outputs.items() if not o.is_switch}
    if kind == "switch":
        return {id_: o for id_, o in analysis.outputs.items() if o.is_switch}
    if kind == "decision":
        return analysis.decisions
    return {id_: u for id_, u in analysis.universes.items() if not u.is_import}
