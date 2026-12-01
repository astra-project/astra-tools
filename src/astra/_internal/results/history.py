"""History: what git holds of the records of the analysis's results, read on demand. A
feature beyond the specification, built on its records and their places: nothing is indexed,
and nothing kept in the cache.

A result is named by its id in the resolved analysis: its address, the `address` of the record
at its place, after the key of its output's `astra.yaml` and a colon where that isn't the
analysis's. The record's versions are its file at each commit along HEAD's history that changed
it, in the repository read (`Repository.log`), each read as a checker reads a record
(`records.read_record`), so a version that breaks a parse or schema rule says so. Four queries:

- `timeline`: each version of a result's record, newest first;
- `lineage`: what a result was made from, as its record at HEAD gives it, each entry with its
  hash and, for a result, the version of that result's record whose hash and size are the ones
  recorded, committed no later than the record that lists them, and so on down; or, `used_by`,
  the results whose records list it;
- `find`: the versions whose `content_hash`, or whose environment, is the one asked for;
- `get`: the bytes a result had at a commit, checked against its record there.

History is read only of a valid stack, one that resolves (`resolve.read`).
"""

from __future__ import annotations

from dataclasses import dataclass

from astra._internal.analysis.resolve import Resolved, input_path, reads
from astra._internal.analysis.stack import Identity
from astra._internal.analysis.universes import At, Place, place
from astra._internal.documents.catalogue import Catalogue
from astra._internal.documents.contract import Contract
from astra._internal.results.hashing import Digest, digest_bytes, recorded
from astra._internal.results.records import read_record
from astra._internal.sources.reader import CommitReader
from astra._internal.sources.remote import Remotes
from astra.model.diagnostic import Diagnostic
from astra.model.provenance_record import ProvenanceRecord


class RequestError(ValueError):
    """What is asked for isn't there: a revision that names no commit, an id that is no
    result's. A usage error."""


class NotInHistoryError(Exception):
    """What a query asks for isn't in git: no record of the result at that commit, or not the
    bytes it records."""


@dataclass(frozen=True)
class Version:
    """A result's record at one commit."""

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
    place: Place | None  # for a result, its place; neither where the output has no such entry
    # today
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
        self.results = resolved.results  # by id, each after every result it reads
        self._contract = Contract.load(Catalogue.load())
        self._kept: dict[tuple[Identity, str], tuple[Version, ...]] = {}

    def timeline(self, id_: str) -> tuple[Version, ...]:
        """Each version of the record of the result `id_`, newest first. Raises RequestError
        where no result has that id."""
        return self._versions(self._named(id_))

    def lineage(self, id_: str, *, used_by: bool = False) -> Lineage:
        """What the result `id_` was made from, as its record at HEAD gives it, and so on down;
        or, with `used_by`, the results whose records at HEAD list it. Raises RequestError where
        no result has that id."""
        # HEAD's record, and each entry's version with its hash and size (`_made`).
        result = self._named(id_)
        versions = self._versions(result)
        version = versions[0] if versions else None
        kept = place(self.stack, result)
        if version is None or not isinstance(version.record, ProvenanceRecord):
            return Lineage(kept, version, (), ())
        if used_by:
            return Lineage(kept, version, (), self._users(result))
        return Lineage(kept, version, self._inputs(result, version), ())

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
            for result in self.results.values()
            for version in self._versions(result)
            if isinstance(version.record, ProvenanceRecord)
            and (
                version.record.content_hash == content_hash
                or version.record.generated_by.environment.iri == environment
            )
        )

    def get(self, id_: str, revision: str) -> bytes:
        """The bytes the result `id_` had at the commit `revision` names in the repository that
        holds its output's `astra.yaml`: those at its default place there, which are the ones
        its record at its place there gives. Raises RequestError where no result has that id or
        `revision` names no commit, and NotInHistoryError where that commit holds no record of
        the result, or not the bytes it gives."""
        result = self._named(id_)
        kept = place(self.stack, result)
        member = self.stack.analyses[result[0].analysis]
        repo = member.reader.repo
        assert repo is not None  # a stack is bound only in a repository
        commit = repo.commit(revision)
        if commit is None:
            raise RequestError(f"`{revision}` names no commit of {repo.top}")
        reader = CommitReader(repo, commit, member.url, self.remotes)
        record = read_record(reader, kept.record, self._contract)
        if not isinstance(record, ProvenanceRecord) or record.address != kept.address:
            what = "no record" if record is None else f"no valid record of `{kept.address}`"
            raise NotInHistoryError(f"{commit} holds {what} at {kept.record}")
        entry = reader.stat(kept.bytes)
        if entry is None or entry.kind != "file":  # bytes left out of git
            raise NotInHistoryError(
                f"{commit} holds no file at {kept.bytes}: its bytes aren't in git there"
            )
        data = reader.read(kept.bytes)
        if digest_bytes(data) != recorded(record):
            raise NotInHistoryError(
                f"the bytes at {kept.bytes} in {commit} aren't the ones its record there gives"
            )
        return data

    def _named(self, id_: str) -> At:
        """The result whose id is `id_`. Raises RequestError where none has it."""
        # An id is read against the analysis as it now resolves.
        found = self.results.get(id_)
        if found is None:
            raise RequestError(f"`{id_}` is the id of no result: `astra status` lists them")
        return found

    def _versions(self, result: At) -> tuple[Version, ...]:
        """Each version of the record of `result`, newest first: its file at each commit along
        HEAD's history that changed it, in the repository read; for a result from a commit, the
        one at that commit."""
        analysis, kept = result[0].analysis, place(self.stack, result)
        key = (analysis, kept.record)
        if key not in self._kept:
            reader = self.stack.analyses[analysis].reader
            if self._from_commit(result):  # its one version, at the declared commit
                assert analysis.commit is not None
                found = read_record(reader, kept.record, self._contract)
                self._kept[key] = (Version(kept, analysis.commit, found),)
            else:
                repo, versions = reader.repo, []
                assert repo is not None  # a stack is bound only in a repository
                for commit in repo.log(kept.record):
                    at = CommitReader(repo, commit, None, self.remotes)
                    versions.append(
                        Version(kept, commit, read_record(at, kept.record, self._contract))
                    )
                self._kept[key] = tuple(versions)
        return self._kept[key]

    def _inputs(self, result: At, version: Version) -> tuple[Link, ...]:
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
            read = (through.target, through.universe)
            made = self._made(read, recorded(item), result, version)
            below = () if made is None else self._inputs(read, made)
            links.append(
                Link(item.entry, recorded(item), None, place(self.stack, read), made, below)
            )
        return tuple(links)

    def _users(self, result: At) -> tuple[Use, ...]:
        """Each result that reads `result` and whose record at HEAD lists it, with the hash and
        size it gives, and the version of `result`'s record that gives them."""
        uses = []
        for user in self.results.values():
            for entry, through in reads(self.context, user):
                if (through.target, through.universe) != result:
                    continue
                versions = self._versions(user)
                record = versions[0].record if versions else None
                if not isinstance(record, ProvenanceRecord):
                    continue
                for item in record.generated_by.inputs:
                    if item.entry == entry.written:
                        made = self._made(result, recorded(item), user, versions[0])
                        uses.append(Use(versions[0], item.entry, recorded(item), made))
        return tuple(uses)

    def _made(self, result: At, digest: Digest, by: At, listed: Version) -> Version | None:
        """The newest version of `result`'s record that gives `digest`, which `listed`, a
        version of `by`'s record, lists: where the two records are in one repository, one
        committed with `listed` or before it, since a recipe can't have read a later run."""
        # No later than the record that lists it, where one repository holds both.
        repo = self.stack.analyses[result[0].analysis].reader.repo
        lister = self.stack.analyses[by[0].analysis].reader.repo
        bounded = not self._from_commit(result) and repo == lister
        return next(
            (
                version
                for version in self._versions(result)
                if isinstance(version.record, ProvenanceRecord)
                and recorded(version.record) == digest
                and (
                    not bounded
                    or (repo is not None and repo.is_ancestor(version.commit, listed.commit))
                )
            ),
            None,
        )

    def _from_commit(self, result: At) -> bool:
        """Whether `result` is a result from a commit, read through its record there."""
        return result[0].analysis.commit != self.stack.root.commit
