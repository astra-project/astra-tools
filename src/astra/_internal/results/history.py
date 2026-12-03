"""History: what git holds of the records of the resolved analysis's results, read on demand.
A feature beyond the specification, built on its records and their places: nothing is indexed,
and nothing kept in the cache.

A result is named by its id or, where no other result has it, its address, the `address` of the
record at its place. What a query gives names it by its id alone, which is one result's, where
two results of different analyses can have one address. The record's versions are its file at
each commit along HEAD's history that changed it (`Repository.log`), in the repository that
holds the analysis the result belongs to, each read as a checker reads a record
(`records.read_record`), so a version that breaks a parse or schema rule says so. Four queries:

- `timeline`: each version of a result's record, newest first;
- `lineage`: what a result was made from, as its record at HEAD gives it, each entry with its
  hash and, for a result, the version of that result's record whose hash and size are the
  ones recorded, committed no later than the record that lists them, and so on down; or,
  `used_by`, the results whose records list it;
- `find`: the versions whose `content_hash`, or whose environment, is the one asked for;
- `get`: the bytes a result had at a commit, checked against its record there.

History is read only of a valid stack, one that resolves (`resolve.read`).
"""

from __future__ import annotations

from dataclasses import dataclass

from astra._internal.analysis.resolve import Resolved, input_path, reads
from astra._internal.analysis.stack import Identity
from astra._internal.analysis.universes import Identified, Place, place
from astra._internal.documents.catalogue import Catalogue
from astra._internal.documents.contract import Contract
from astra._internal.results.hashing import Digest, digest_bytes, recorded
from astra._internal.results.records import read_record
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import CommitReader
from astra._internal.sources.remote import Remotes
from astra.model.diagnostic import Diagnostic
from astra.model.provenance_record import ProvenanceRecord


class RequestError(ValueError):
    """What is asked for isn't there: a revision that names no commit, an id or an address that
    names no result. A usage error."""


class NotInHistoryError(Exception):
    """What a query asks for isn't in git: no record of the result at that commit, or not the
    bytes it records."""


@dataclass(frozen=True)
class Version:
    """A result's record at one commit."""

    id: str  # the result's id, as `astra status` lists it
    place: Place  # the result's place: its address and record's path
    commit: str  # the commit that changed the record's file there; for a result read through
    # its record, the commit its analysis is read at
    record: ProvenanceRecord | tuple[Diagnostic, ...] | None  # what the file holds: a record, the
    # parse or schema rules it breaks, or None where that commit removed it


@dataclass(frozen=True)
class Link:
    """An entry of a record's `inputs`, and what the recipe read through it."""

    entry: str  # as the record lists it
    digest: Digest  # the hash and size the record gives
    path: str | None  # for an input, its file, as the analysis now reads it: a leaf
    id: str | None  # for a result, its id; neither where the output has no such entry today
    version: Version | None  # the newest version of that result's record that gives these
    # hash and size, committed no later than the record that lists them; None where none does
    inputs: tuple[Link, ...]  # what that version was made from


@dataclass(frozen=True)
class Use:
    """A result whose record lists another's: the other way of a lineage."""

    version: Version  # its record, as HEAD has it
    entry: str  # the entry of its `inputs` that reads the other
    digest: Digest  # the hash and size it gives for it
    read: Version | None  # the newest version of the other's record that gives them,
    # committed no later than this record; None where none does


@dataclass(frozen=True)
class Lineage:
    """A result's record as HEAD has it, and what it was made from or what uses it."""

    place: Place
    version: Version | None  # the newest version; None where its record was never committed
    inputs: tuple[Link, ...]  # without `used_by`: what that record says it was made from
    users: tuple[Use, ...]  # with `used_by`: each result whose record at HEAD lists it


class History:
    """The history of the records of a valid stack's results, each version read once."""

    def __init__(self, resolved: Resolved, remotes: Remotes | None = None) -> None:
        self.context = resolved.context
        self.stack = resolved.context.stack
        self.remotes = remotes or Remotes()
        self.ids = resolved.identified  # each result by id, each after every result it reads
        self.results = tuple(resolved.identified.values())
        self._ids = {result: id_ for id_, result in resolved.identified.items()}
        self._contract = Contract.load(Catalogue.load())
        self._kept: dict[tuple[Identity, str], tuple[Version, ...]] = {}

    def timeline(self, address: str) -> tuple[Version, ...]:
        """Each version of the record of the result `address` names, newest first. Raises
        RequestError where it names none (`_named`)."""
        return self._versions(*self._named(address))

    def lineage(self, address: str, *, used_by: bool = False) -> Lineage:
        """What the result `address` names was made from, as its record at HEAD gives it, and
        so on down; or, with `used_by`, the results whose records at HEAD list it. Raises
        RequestError where it names none (`_named`)."""
        # HEAD's record, and each entry's version with its hash and size (`_made`).
        result, at = self._named(address)
        versions = self._versions(result, at)
        version = versions[0] if versions else None
        if version is None or not isinstance(version.record, ProvenanceRecord):
            return Lineage(at, version, (), ())
        if used_by:
            return Lineage(at, version, (), self._users(result))
        return Lineage(at, version, self._inputs(result, version), ())

    def find(
        self, *, content_hash: str | None = None, environment: str | None = None
    ) -> tuple[Version, ...]:
        """The versions of the results' records whose `content_hash` is `content_hash`, or whose
        environment's IRI is `environment`, each result after what it reads, its newest first.
        Raises ValueError unless exactly one of the two is given."""
        # Today's results' records, by their own hash or IRI, as written.
        if (content_hash is None) == (environment is None):
            raise ValueError("give exactly one of `content_hash` and `environment`")
        return tuple(
            version
            for result in self.results
            for version in self._versions(result, place(self.stack, result))
            if isinstance(version.record, ProvenanceRecord)
            and (
                version.record.content_hash == content_hash
                or version.record.generated_by.environment.iri == environment
            )
        )

    def get(self, address: str, revision: str) -> bytes:
        """The bytes the result `address` names had at the commit `revision` names in the
        repository that holds its analysis: those at its default place there, which are the
        ones its record at its place there gives. Raises RequestError where `address` names no
        result (`_named`) or `revision` names no commit, and NotInHistoryError where that commit
        holds no record of the result, or not the bytes it gives."""
        result, at = self._named(address)
        repo = self._held(result)
        commit = repo.commit(revision)
        if commit is None:
            raise RequestError(f"`{revision}` names no commit of {repo.top}")
        reader = CommitReader(repo, commit, self.stack.analyses[result.owner].url, self.remotes)
        record = read_record(reader, at.record, self._contract)
        if not isinstance(record, ProvenanceRecord) or record.address != at.address:
            what = "no record" if record is None else f"no valid record of `{at.address}`"
            raise NotInHistoryError(f"{commit} holds {what} at {at.record}")
        entry = reader.stat(at.bytes)
        if entry is None or entry.kind != "file":  # bytes left out of git
            raise NotInHistoryError(
                f"{commit} holds no file at {at.bytes}: its bytes aren't in git there"
            )
        data = reader.read(at.bytes)
        if digest_bytes(data) != recorded(record):
            raise NotInHistoryError(
                f"the bytes at {at.bytes} in {commit} aren't the ones its record there gives"
            )
        return data

    def _named(self, address: str) -> tuple[Identified, Place]:
        """The result whose id is `address` or, where no other result has it, whose address
        is, and its place. Raises RequestError where none has it, or several have that address."""
        # An id or address is read against the analysis as it now resolves.
        if address in self.ids:
            result = self.ids[address]
            return result, place(self.stack, result)
        found = [
            (result, at)
            for result in self.results
            if (at := place(self.stack, result)).address == address
        ]
        if len(found) != 1:
            which = "no result" if not found else f"{len(found)} results"
            raise RequestError(
                f"`{address}` is the address of {which}: give a result's id, as `astra status` "
                "lists them"
            )
        return found[0]

    def _versions(self, result: Identified, place: Place) -> tuple[Version, ...]:
        """Each version of the record at `place` of `result`, newest first: its file at each
        commit along HEAD's history that changed it, in the repository that holds the analysis
        it belongs to; for a result read through its record, the one at the commit its
        analysis is read at."""
        key = (result.owner, place.record)
        if key not in self._kept:
            if self._from_commit(result):  # its one version, at the declared commit
                assert result.owner.commit is not None
                reader = self.stack.analyses[result.owner].reader
                found = read_record(reader, place.record, self._contract)
                self._kept[key] = (Version(self._ids[result], place, result.owner.commit, found),)
            else:
                repo, versions = self._held(result), []
                for commit in repo.log(place.record):
                    reader = CommitReader(repo, commit, None, self.remotes)
                    found = read_record(reader, place.record, self._contract)
                    versions.append(Version(self._ids[result], place, commit, found))
                self._kept[key] = tuple(versions)
        return self._kept[key]

    def _inputs(self, result: Identified, version: Version) -> tuple[Link, ...]:
        """What `version` of `result`'s record, one that holds a record, says the recipe read,
        each entry matched with what `result` reads today: an input's file, or the result it
        reads, with the version of its record that gives the hash and size recorded (`_made`),
        and what that one read."""
        assert isinstance(version.record, ProvenanceRecord)
        today = {entry.written: through for entry, through in reads(self.context, result)}
        links = []
        for item in version.record.generated_by.inputs:
            through = today.get(item.entry)
            if through is None or through.target.kind == "input":
                path = None if through is None else input_path(self.stack, through.target)
                links.append(Link(item.entry, recorded(item), path, None, None, ()))
                continue
            read = Identified(through.target, through.universe)
            at = place(self.stack, read)
            made = self._made(read, at, recorded(item), result, version)
            below = () if made is None else self._inputs(read, made)
            links.append(Link(item.entry, recorded(item), None, self._ids[read], made, below))
        return tuple(links)

    def _users(self, result: Identified) -> tuple[Use, ...]:
        """Each result that reads `result` and whose record at HEAD lists it, with the hash and
        size it gives, and the version of `result`'s record that gives them."""
        own = place(self.stack, result)
        uses = []
        for user in self.results:
            for entry, through in reads(self.context, user):
                if Identified(through.target, through.universe) != result:
                    continue
                versions = self._versions(user, place(self.stack, user))
                record = versions[0].record if versions else None
                if not isinstance(record, ProvenanceRecord):
                    continue
                for item in record.generated_by.inputs:
                    if item.entry == entry.written:
                        made = self._made(result, own, recorded(item), user, versions[0])
                        uses.append(Use(versions[0], item.entry, recorded(item), made))
        return tuple(uses)

    def _made(
        self, result: Identified, place: Place, digest: Digest, by: Identified, listed: Version
    ) -> Version | None:
        """The newest version of `result`'s record at `place` that gives `digest`, which
        `listed`, a version of `by`'s record, lists: where the two records are in one
        repository, one committed with `listed` or before it, since a recipe can't have read a
        later run."""
        # No later than the record that lists it, where one repository holds both.
        repo, lister = self._held(result), self._held(by)
        bounded = not self._from_commit(result) and repo == lister
        return next(
            (
                version
                for version in self._versions(result, place)
                if isinstance(version.record, ProvenanceRecord)
                and recorded(version.record) == digest
                and (not bounded or repo.is_ancestor(version.commit, listed.commit))
            ),
            None,
        )

    def _from_commit(self, result: Identified) -> bool:
        """Whether `result` is a result from a commit, read through its record there."""
        return result.owner.commit != self.stack.root.commit

    def _held(self, result: Identified) -> Repository:
        """The repository that holds the analysis `result` belongs to."""
        repo = self.stack.analyses[result.owner].reader.repo
        assert repo is not None  # NOT_IN_REPOSITORY
        return repo
