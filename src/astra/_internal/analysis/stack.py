"""Binding: the analysis stack, read once each, with every address resolved.

`bind` reads the `astra.yaml` at the top of the tree a reader reads, the analysis, and follows
every declaration, reading each `astra.yaml` once by its identity: its folder, from the top of
the repository it is read in, and the commit it is read at, or None for the working tree. A
declaration by `path` alone is read as the declaring file is, and stays in its repository; one
with a `commit` names the top of the repository that holds the declaring file, or, in a file
read from a remote, of that remote, at that commit, through a `CommitReader`; one with a `url`
the top of that repository at its commit, from its store in the cache (`sources.remote`). Each
file is loaded (`load`) and checked by the contract (`contract`); one that breaks a parse or
schema rule, or `UNSUPPORTED_SPEC_VERSION`, isn't a valid document, its declarations aren't
followed and its analysis is undetermined. Inside an analysis read at a commit, each
diagnostic's location carries the commit, and the URL it was got from.

Each declaration keeps what it reached, or why it reached nothing. Every address of every valid
file is then resolved through its chain of declarations to an element, the identity of the
`astra.yaml` that holds it, a kind and an id, or to nothing. A switch's addresses, its
`decision` and its cases by option, are also kept by switch (`Stack.switches`). Binding reports
nothing about addresses or declarations: the rules do (`rules`).
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal

from astra._internal.documents.catalogue import Catalogue, json_pointer
from astra._internal.documents.contract import Contract
from astra._internal.documents.document import Analysis, AnalysisDeclaration
from astra._internal.documents.grammar import Address, parse_address, parse_reference
from astra._internal.documents.load import Document, ParseError, load_yaml
from astra._internal.sources import paths
from astra._internal.sources.reader import CommitReader, Reader, read_at
from astra._internal.sources.remote import Remotes
from astra.model.diagnostic import Diagnostic, Location

Pointer = tuple[str | int, ...]


@dataclass(frozen=True)
class Identity:
    """What an `astra.yaml` of the stack is known by: its folder, as a path from the top of the
    repository it is read in ("" for the top), and the commit it is read at, None for the
    working tree. One folder at one commit is one analysis or sub-analysis however it is
    declared."""

    folder: str
    commit: str | None = None

    @property
    def top(self) -> Identity:
        """The analysis at the top of the repository this is read in, in the same tree: the one
        whose universes set its decisions and name its pins."""
        return Identity("", self.commit)

    def __str__(self) -> str:
        folder = self.folder or "."
        return folder if self.commit is None else f"{folder} at {self.commit}"


Outcome = Literal["reached", "invalid", "outside", "missing", "absent", "unreachable"]
"""What a declaration reached:

- `reached`: an analysis whose `astra.yaml` is a valid document;
- `invalid`: an analysis whose file isn't one, so undetermined;
- `outside`: nothing, since its `path` goes above the top, or into another repository
  (`DECLARATION_OUTSIDE_REPOSITORY`);
- `missing`: nothing, since its folder holds no `astra.yaml` file, reached through no symlink,
  or, with a `commit`, isn't the top of its repository (`MISSING_DECLARED_ANALYSIS`);
- `absent`: nothing, since the repository that holds the declaring file hasn't its `commit`
  (`COMMIT_NOT_FOUND`);
- `unreachable`: nothing, since its commit can't be got from its remote
  (`REMOTE_UNREACHABLE`).

Every outcome but `reached` leaves the declared analysis undetermined.
"""


@dataclass(frozen=True)
class Declaration:
    """An entry of an analysis's `analyses`, and what it reached."""

    owner: Identity  # the analysis whose file declares it
    id: str
    declared: AnalysisDeclaration
    outcome: Outcome
    folder: str | None = None  # the folder its `path` names, tidied; None above the top
    reached: Identity | None = None  # set where the outcome is `reached` or `invalid`
    unreachable: tuple[str, str] | None = None  # the URL and commit that can't be got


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
"""An element's kind."""


@dataclass(frozen=True)
class Element:
    """An element an address resolves to: the `astra.yaml` that holds it, known by its identity,
    a kind and an id. Two addresses that resolve to one Element are two spellings of it."""

    analysis: Identity
    kind: Kind
    id: str


Field = Literal["inputs", "decisions", "decision", "case", "selection", "artifact"]
"""Where an address is written: `Output.inputs`; `Output.decisions`; `decision`, a switch's
`decision`; `case`, a value of a switch's `cases`; a key of `Universe.decisions` (`selection`);
and `Evidence.artifact`."""

TAKES: Mapping[Field, tuple[Kind, ...]] = MappingProxyType(
    {
        "inputs": ("input", "output", "switch"),  # an id two kinds share names nothing
        "decisions": ("decision",),
        "decision": ("decision",),
        "case": ("input", "output", "switch"),
        "selection": ("decision",),
        "artifact": ("output",),
    }
)
"""The kinds of element each field's address resolves to (Rules `UNRESOLVED_ADDRESS`). An
address whose id is an element of more than one of them, as an input and an output or a switch
sharing an id (`AMBIGUOUS_ID`), names nothing."""


@dataclass(frozen=True)
class Resolution:
    """One address as written, and what it resolves to."""

    file: Identity  # the analysis whose astra.yaml writes it, where it is read
    owner: Element | None  # the output, switch or entry of `universes` it is written in; None
    # for evidence
    field: Field
    pointer: Pointer  # where it is written; for a key of Universe.decisions, the map
    key: str | None  # the key of Universe.decisions; otherwise None
    written: str  # the value as written
    address: Address  # without a pin
    pin: str | None  # a pinned address's pin
    option: str | None  # the option a selection names or, for a case, the option it is keyed by
    chain: tuple[Declaration, ...]  # the declarations it goes through, as far as they resolve
    element: Element | None  # None where it names nothing
    undetermined: bool  # it goes through a declaration whose analysis is undetermined


@dataclass(frozen=True)
class Switch:
    """A switch's addresses as resolved: its `decision`, and its `cases` by option."""

    decision: Resolution  # field "decision"
    cases: Mapping[str, Resolution]  # field "case", by the option id each is keyed by


@dataclass(frozen=True)
class Stack:
    """The analysis and every `astra.yaml` it reaches through declarations (Rules *stack*)."""

    root: Identity  # the analysis at the top of the tree read
    analyses: Mapping[Identity, Member]  # in the order they were reached, the root first
    resolutions: tuple[Resolution, ...]  # every address of every valid file
    switches: Mapping[Element, Switch]  # every switch of every valid file, as `resolutions`
    # orders them

    def analysis(self, identity: Identity) -> Analysis:
        """The content of `identity`'s file, which is a valid document: every one an address
        resolves into is one."""
        analysis = self.analyses[identity].analysis
        assert analysis is not None
        return analysis

    def determined(self) -> Iterator[tuple[Member, Analysis]]:
        """Each analysis whose file is a valid document, with its content: those the validator
        layer checks."""
        for member in self.analyses.values():
            if member.analysis is not None:
                yield member, member.analysis

    def location(self, identity: Identity, pointer: Pointer, key: str | None = None) -> Location:
        """Where `pointer`, and its key `key`, are in `identity`'s astra.yaml."""
        member = self.analyses[identity]
        found = None if member.document is None else member.document.position(pointer, key)
        line, column = found or (None, None)
        commit, url = member.identity.commit, member.url
        return Location(member.file, json_pointer(pointer), line, column, key, commit, url)


@dataclass(frozen=True)
class _Place:
    """Where an analysis is read: its identity, its reader, and the remote its commit was got
    from, if any."""

    identity: Identity
    reader: Reader
    url: str | None


def bind(
    reader: Reader, catalogue: Catalogue | None = None, remotes: Remotes | None = None
) -> tuple[Stack | None, tuple[Diagnostic, ...]]:
    """The stack of the analysis at the top of the tree `reader` reads, and the parse and schema
    diagnostics of its files. The stack is None where the analysis's file isn't a valid
    document, and where it is in no repository, whose declarations aren't followed. Commits are
    got from remotes through `remotes`. Raises OSError where a file that is there can't be
    read."""
    catalogue = catalogue or Catalogue.load()
    contract = Contract.load(catalogue)
    remotes = remotes or Remotes()
    diagnostics: list[Diagnostic] = []
    members: dict[Identity, Member] = {}

    def read(place: _Place) -> Analysis | None:
        identity = place.identity
        file = posixpath.join(identity.folder, "astra.yaml")
        document, found = _status(place.reader.read(file), file, contract, catalogue)
        diagnostics.extend(
            replace(d, location=replace(d.location, commit=identity.commit, url=place.url))
            for d in found
        )
        analysis = None if found or document is None else Analysis.from_json(document.value)
        members[identity] = Member(
            identity, place.reader, file, document, analysis, MappingProxyType({}), place.url
        )
        return analysis

    commit, url = read_at(reader)
    top = _Place(Identity("", commit), reader, url)
    if read(top) is None or reader.repo is None:
        return None, tuple(diagnostics)
    todo = [top]
    while todo:
        owner = todo.pop(0)
        analysis = members[owner.identity].analysis
        assert analysis is not None
        declarations: dict[str, Declaration] = {}
        for id_, declared in analysis.analyses.items():
            declaration, place = _follow(remotes, owner, id_, declared)
            if place is not None and place.identity not in members:
                if read(place) is not None:
                    todo.append(place)
            if declaration.reached is not None and members[declaration.reached].analysis is None:
                declaration = replace(declaration, outcome="invalid")
            declarations[id_] = declaration
        member = members[owner.identity]
        members[owner.identity] = replace(member, declarations=MappingProxyType(declarations))
    resolutions = tuple(
        resolution
        for member in members.values()
        if member.analysis is not None
        for resolution in _resolutions(members, member.identity, member.analysis)
    )
    stack = Stack(top.identity, MappingProxyType(members), resolutions, _switches(resolutions))
    return stack, tuple(diagnostics)


def _status(
    data: bytes, file: str, contract: Contract, catalogue: Catalogue
) -> tuple[Document | None, tuple[Diagnostic, ...]]:
    """The document, and its parse and schema diagnostics: a file that can't be read is checked
    no further."""
    try:
        document = load_yaml(data)
    except ParseError as error:
        location = Location(file, "", error.line, error.column)
        return None, (catalogue.diagnostic(error.code, error.message, location),)
    return document, contract.check_analysis(document, file)


def _follow(
    remotes: Remotes, owner: _Place, id_: str, declared: AnalysisDeclaration
) -> tuple[Declaration, _Place | None]:
    """What a declaration of `owner`'s file reaches, and where that file is read: by `path`
    alone, as `owner` is read, a folder of its repository; with a `commit`, the top of the
    repository that holds the declaring file or, in a file read from a remote, of that remote,
    at that commit; with a `url`, the top of that repository at its commit."""

    def stop(
        outcome: Outcome, folder: str | None, unreachable: tuple[str, str] | None = None
    ) -> tuple[Declaration, None]:
        return Declaration(owner.identity, id_, declared, outcome, folder, None, unreachable), None

    commit, reader, url = declared.commit, owner.reader, owner.url
    folder: str | None
    if declared.url is not None:
        assert commit is not None  # URL_WITHOUT_COMMIT is the schema's
        folder, repo = "", remotes.get(declared.url, commit)
        if repo is None:
            return stop("unreachable", folder, (declared.url, commit))
        reader, url = CommitReader(repo, commit, declared.url, remotes), declared.url
    else:
        assert declared.path is not None  # INVALID_DECLARATION_SOURCE is the schema's
        folder = paths.join(owner.identity.folder, declared.path)
        if folder is None:
            return stop("outside", None)
        if commit is not None:
            if url is None:  # a file of the local repository: its own commit
                repo = owner.reader.repo
                assert repo is not None  # a stack is bound only in a repository
                if not repo.has_commit(commit):
                    return stop("absent", folder)
            else:  # a file read from a remote: that remote's
                repo = remotes.get(url, commit)
                if repo is None:
                    return stop("unreachable", folder, (url, commit))
            if folder:  # with a commit, the top of a repository
                return stop("missing", folder)
            reader = CommitReader(repo, commit, url, remotes)
        elif _another_repository(reader, folder):
            return stop("outside", folder)
    entry = reader.stat(posixpath.join(folder, "astra.yaml"))
    if entry is None or entry.kind != "file":
        return stop("missing", folder)
    place = _Place(Identity(folder, read_at(reader)[0]), reader, url)
    return Declaration(owner.identity, id_, declared, "reached", folder, place.identity), place


def _another_repository(reader: Reader, folder: str) -> bool:
    """Whether `folder`, or a folder on the way to it, is the top of another repository: a
    gitlink."""
    segments = folder.split("/") if folder else []
    for count in range(1, len(segments) + 1):
        entry = reader.stat("/".join(segments[:count]))
        if entry is not None and entry.kind == "gitlink":
            return True
    return False


def _resolutions(
    members: Mapping[Identity, Member], file: Identity, analysis: Analysis
) -> Iterator[Resolution]:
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
        chain, element, undetermined = _resolve(members, file, address, TAKES[field])
        return Resolution(
            file, owner, field, pointer, key, written, address, pin, option, chain, element,
            undetermined,
        )  # fmt: skip

    for id_, output in analysis.outputs.items():
        owner = Element(file, "output", id_)
        for index, text in enumerate(output.inputs):
            reference = parse_reference(text)
            pointer: Pointer = ("outputs", id_, "inputs", index)
            yield resolve(owner, "inputs", pointer, text, reference.address, pin=reference.pin)
        for index, text in enumerate(output.decisions):
            pointer = ("outputs", id_, "decisions", index)
            yield resolve(owner, "decisions", pointer, text, parse_address(text))
    for id_, switch in analysis.switches.items():  # its `decision`, then its cases in order
        owner = Element(file, "switch", id_)
        pointer = ("switches", id_, "decision")
        yield resolve(owner, "decision", pointer, switch.decision, parse_address(switch.decision))
        for option_id, text in switch.cases.items():
            reference = parse_reference(text)
            pointer = ("switches", id_, "cases", option_id)
            yield resolve(
                owner, "case", pointer, text, reference.address, pin=reference.pin,
                option=option_id,
            )  # fmt: skip
    for id_, universe in analysis.universes.items():
        owner = Element(file, "universe", id_)
        for text, option_id in universe.decisions.items():
            pointer = ("universes", id_, "decisions")
            address = parse_address(text)
            yield resolve(owner, "selection", pointer, text, address, key=text, option=option_id)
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


def _resolve(
    members: Mapping[Identity, Member], file: Identity, address: Address, kinds: Sequence[Kind]
) -> tuple[tuple[Declaration, ...], Element | None, bool]:
    """The chain of declarations `address` goes through from `file`, the element it resolves
    to, and whether it goes through an undetermined analysis. An id that is an element of more
    than one of `kinds` resolves to none."""
    chain: list[Declaration] = []
    current = file
    for id_ in address.declarations:
        declaration = members[current].declarations.get(id_)
        if declaration is None:
            return tuple(chain), None, False
        chain.append(declaration)
        if declaration.outcome != "reached" or declaration.reached is None:
            return tuple(chain), None, True
        current = declaration.reached
    analysis = members[current].analysis
    assert analysis is not None  # a declaration that reaches an invalid file is `invalid`
    found = [kind for kind in kinds if address.id in _elements(analysis, kind)]
    element = Element(current, found[0], address.id) if len(found) == 1 else None
    return tuple(chain), element, False


def _switches(resolutions: Sequence[Resolution]) -> Mapping[Element, Switch]:
    """Each switch, with its `decision` and its cases as resolved: a switch's `decision` comes
    before its cases in `resolutions` (`_resolutions`)."""
    decisions: dict[Element, Resolution] = {}
    cases: dict[Element, dict[str, Resolution]] = {}
    for resolution in resolutions:
        owner, option = resolution.owner, resolution.option
        if resolution.field == "decision":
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
        return analysis.outputs
    if kind == "switch":
        return analysis.switches
    if kind == "decision":
        return analysis.decisions
    return analysis.universes
