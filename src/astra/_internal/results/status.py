"""status(): the status of each result the specification identifies, and of the evidence that
cites one.

A checker reads records only through the results the resolved analysis gives
(`resolve.resolve`), each after what it reads. At a result's place:

- the record: none is there (`MISSING_RECORD`); it breaks a parse or schema rule, by the record
  schema its minor version picks (`INVALID_RECORD`); its `address` isn't the place's
  (`MISPLACED_RECORD`); its `inputs` aren't one item for each entry its output lists at the
  commit it names (`MISSING_RECORD_INPUTS`). Each leaves the result `missing`, and the last two
  are checked only on a record that breaks neither of the first two;
- the result is then `stale` where something `STALE_RESULT` compares has changed since the
  record's commit, the stack as it was there bound through a CommitReader, from the top of its
  repository, or where that commit can't be read or has no such output;
  for each switch an entry reads through, that is the decision it switches on, the option
  selected for it where it is read and the case it takes, whatever bytes result (Results *made
  from*); otherwise it is `unchanged`. An input is compared through git: the object git holds
  for its file, or its stand-in's, at the record's commit and now, as a recipe reads the
  commit's file; one with uncommitted changes counts as changed, and none is hashed;
- its bytes are `present` where reading its default place gives the record's, through a
  stand-in's link too (`standins.look`), and `absent` otherwise. `ABSENT_RESULT` is for bytes
  that are neither there nor stood in for there, where it has a valid record: a stand-in for
  the recorded bytes, such as a large-file pointer that isn't fetched, breaks nothing.

What is wrong with the result itself is in `Status.why`, a diagnostic for each rule it breaks;
that it reads a result that isn't unchanged, or one made again since with other bytes, is in
`Status.stale_inputs`, by entry, and is no diagnostic of its own, as the reason is the other
result's. So a result that is `stale` with no error in `why` is stale only through what it
reads: it is unchanged again once each of those is built with the bytes its record gives for
the entry (Results *made from*), which a runner that builds them can tell without a second
check.

A result from a commit is read through its record at the declared commit, and the hashes of
the results it reads are taken from their records; only one that a recipe reads gets a bytes
status. Evidence gets the status of the results it cites (`STALE_EVIDENCE`): that of the working
tree, and that of an analysis declared with a `commit` only where it cites a result. Each
input's bytes are reported as a result's are, by its ref.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

from astra._internal.analysis.resolve import Resolved, input_path, reads, selected
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, Member, bind
from astra._internal.analysis.universes import Identified, Place, Selection, Step, Through, place
from astra._internal.documents.catalogue import Catalogue
from astra._internal.documents.contract import Contract
from astra._internal.results import hashing
from astra._internal.results.records import read_record
from astra._internal.sources import standins
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import CommitReader
from astra._internal.sources.remote import Remotes
from astra._internal.sources.standins import Found
from astra.model.diagnostic import Diagnostic, Location
from astra.model.provenance_record import ProvenanceRecord
from astra.model.resolved_analysis import Result
from astra.model.status_report import Bytes, EvidenceStatus, State, Status, StatusReport

CODES = frozenset(
    {
        "MISSING_RECORD",
        "INVALID_RECORD",
        "MISPLACED_RECORD",
        "MISSING_RECORD_INPUTS",
        "STALE_RESULT",
        "ABSENT_RESULT",
        "STALE_EVIDENCE",
    }
)
"""The check layer's codes, which this module reports."""

_WORST: tuple[State, ...] = ("missing", "stale", "unchanged")
"""The states, the worst first."""


def status(resolved: Resolved, remotes: Remotes | None = None) -> StatusReport:
    """The status of every result of `resolved`, and of each evidence of the working tree and
    each of an analysis declared with a `commit` that cites a result, its records and bytes read
    in the working tree. Commits are got from remotes through `remotes`."""
    context, analysis = resolved.context, resolved.analysis
    checker = _Checker(context, Contract.load(context.catalogue), remotes or Remotes())
    # Of the results from a commit, only those a recipe reads get a bytes status, and so
    # ABSENT_RESULT.
    read = {source.result for result in analysis.results for source in result.inputs}
    statuses: dict[str, Status] = {}
    for result, identified in zip(analysis.results, resolved.identified.values(), strict=True):
        has_bytes = identified.owner.commit is None or result.id in read
        statuses[result.id] = checker.place(
            result, identified, place(context.stack, identified), statuses, has_bytes
        )
    return StatusReport(
        analysis.head, statuses, tuple(_evidence(resolved, statuses)), checker.inputs(resolved)
    )


def _evidence(resolved: Resolved, statuses: Mapping[str, Status]) -> Iterator[EvidenceStatus]:
    """The status of each evidence that cites an output: each of the working tree, and each of
    an analysis declared with a `commit` that cites a result, as a check covers no other."""
    context = resolved.context
    identities = {key: identity for identity, key in resolved.keys.items()}
    for analysis in resolved.analysis.analyses:
        for insight in (*analysis.prior_insights, *analysis.findings):
            for index, evidence in enumerate(insight.evidence):
                cites = evidence.cites
                if cites is None or (analysis.commit is not None and not cites):
                    continue
                state = _worst(statuses[id_].state for id_ in cites)
                if state == "unchanged":
                    yield EvidenceStatus(insight.ref, index, state)
                    continue
                collection, id_ = insight.ref.split(".")[-2:]
                at = context.at(
                    identities[analysis.key], (collection, id_, "evidence", index, "artifact")
                )
                what = (
                    f"cites {', '.join(f'`{cited}`' for cited in cites)}: "
                    f"{'it is' if len(cites) == 1 else 'one of them is'} {state}"
                    if cites
                    else f"cites no result: `{evidence.artifact}` has none"
                )
                broken = context.diagnostic("STALE_EVIDENCE", f"the evidence {what}", at)
                yield EvidenceStatus(insight.ref, index, state, (broken,))


@dataclass(frozen=True)
class _Then:
    """A result as the commit its record names has it."""

    context: Context  # the stack bound there, from the top of its repository
    output: Element  # its output there, by its analysis's folder and its id
    universe: Element | None  # its universe there, the top's; None for an output's one result
    selection: Selection | None  # its universe's effective selection there; None for an
    # output's one result, and where that universe has none


class _Checker:
    """What one check reads, each once: the stacks bound at the records' commits."""

    def __init__(self, context: Context, contract: Contract, remotes: Remotes) -> None:
        self.context = context
        self.stack = context.stack
        self.catalogue: Catalogue = context.catalogue
        self.contract = contract
        self.remotes = remotes
        self.standins = standins.registered()
        self._bound: dict[tuple[Repository, str], Context | str] = {}
        self._found: dict[tuple[Identity, str], tuple[Found, hashing.Digest | None]] = {}
        self._heads: dict[Repository, tuple[CommitReader, frozenset[str]] | None] = {}
        self._seen: dict[tuple[Identity, str], Found] = {}

    def place(
        self,
        result: Result,
        identified: Identified,
        place: Place,
        statuses: Mapping[str, Status],
        has_bytes: bool,
    ) -> Status:
        """The status of `result`, the result `identified`, at `place`, from those of the
        results it reads (`statuses`)."""
        member = self.stack.analyses[identified.output.analysis]
        at = _location(member, place.record)
        found = read_record(member.reader, place.record, self.contract)
        why: list[Diagnostic] = []
        stale: list[str] = []
        state: State = "missing"
        record = None
        if found is None:
            message = (
                f"no record is at {place.record}: build `{place.address}`, and record it there"
            )
            why.append(self.catalogue.diagnostic("MISSING_RECORD", message, at))
        elif isinstance(found, tuple):
            for broken in found:
                # A record below 0.1 breaks INVALID_RECORD itself, and no other code says why.
                breaks = "" if broken.code == "INVALID_RECORD" else f" ({broken.code})"
                message = f"{broken.message}{breaks}"
                why.append(self.catalogue.diagnostic("INVALID_RECORD", message, broken.location))
        else:
            if found.address != place.address:
                message = (
                    f"the record's address is `{found.address}`, where this place is "
                    f"`{place.address}`'s: a record is the record only of the result it names"
                )
                why.append(self.catalogue.diagnostic("MISPLACED_RECORD", message, at))
            then = self._then(identified, place, found)
            changes: list[str] = []
            if isinstance(then, str):  # stale, since what it is compared with is gone
                changes = [then]
            else:
                why.extend(self._inputs(found, then, at))
                if not why:
                    changes, stale = self._changes(result, identified, found, then, statuses)
            if not why:
                why.extend(
                    self.catalogue.diagnostic("STALE_RESULT", message, at) for message in changes
                )
                state, record = ("stale" if changes or stale else "unchanged"), found
        bytes_: Bytes | None = None
        if has_bytes:
            bytes_, absent = self._bytes(member, place, record)
            why.extend(absent)
        return Status(state, bytes_, record, tuple(why), tuple(stale))

    def _then(self, identified: Identified, place: Place, record: ProvenanceRecord) -> _Then | str:
        """`identified` as the commit `record` names has it: the stack bound there from the top of
        its repository, its output there, by its analysis's folder and its id, and the effective
        selection there of its universe, the top's; or why that can't be read, which leaves it
        `stale`."""
        commit = record.generated_by.commit
        member = self.stack.analyses[identified.output.analysis]
        repo = member.reader.repo
        assert repo is not None  # NOT_IN_REPOSITORY
        if (repo, commit) not in self._bound:
            self._bound[repo, commit] = self._bind(repo, commit, member.url)
        context = self._bound[repo, commit]
        if isinstance(context, str):
            return context
        top = context.stack.root
        analysis = Identity(identified.output.analysis.folder, top.commit)
        output = Element(analysis, "output", identified.output.id)
        if output not in context.written:  # every output of a valid file there
            return f"at {commit[:12]}, the record's commit, `{place.name}` is no output: rebuild it"
        universe, selection = None, None
        if identified.universe is not None:
            universe = Element(top, "universe", identified.universe.id)
            selection = context.selections.get(universe)
        return _Then(context, output, universe, selection)

    def _bind(self, repo: Repository, commit: str, url: str | None) -> Context | str:
        """The stack as it is at `commit` of `repo`, got from `url` where it is a remote's, from
        the top of the repository; or why it can't be read there."""
        got = repo.has_commit(commit) if url is None else self.remotes.get(url, commit) is not None
        if not got:
            where = "its analysis's repository" if url is None else f"`{url}`"
            return f"{where} hasn't the record's commit `{commit}`: rebuild it"
        reader = CommitReader(repo, commit, url, self.remotes)
        entry = reader.stat("astra.yaml")
        if entry is not None and entry.kind == "file":
            stack, _ = bind(reader, self.catalogue, self.remotes)
            if stack is not None:
                return Context(stack, self.catalogue)
        return f"at {commit[:12]}, the record's commit, astra.yaml isn't valid: rebuild it"

    def _inputs(self, record: ProvenanceRecord, then: _Then, at: Location) -> Iterator[Diagnostic]:
        """`MISSING_RECORD_INPUTS`: one item of the record's `inputs` for each entry its output
        lists at the record's commit, matched by `entry`, and no other, in any order."""
        listed = then.context.stack.analysis(then.output.analysis).outputs[then.output.id].inputs
        items = [item.entry for item in record.generated_by.inputs]
        commit = record.generated_by.commit[:12]
        found = [
            f"the record has no item for `{entry}`, which its output lists at {commit}"
            for entry in listed
            if entry not in items
        ]
        for entry in dict.fromkeys(items):
            if entry not in listed:
                found.append(
                    f"the record has an item for `{entry}`, which its output doesn't list at "
                    f"{commit}"
                )
            elif items.count(entry) > 1:
                found.append(f"the record has {items.count(entry)} items for `{entry}`, not one")
        for message in found:
            yield self.catalogue.diagnostic("MISSING_RECORD_INPUTS", message, at)

    def _changes(
        self,
        result: Result,
        identified: Identified,
        record: ProvenanceRecord,
        then: _Then,
        statuses: Mapping[str, Status],
    ) -> tuple[list[str], list[str]]:
        """What has changed, since the commit `record` names, of what `STALE_RESULT` compares
        (Results *made from*). First, what has changed of the result itself, each as a message:
        its output's declaration, the options its decisions select in its universe, for each
        switch an entry reads through the decision it switches on, the option selected for it
        and the case it takes, and the content of its inputs. Then each entry that reads a
        result that isn't unchanged, or one made again since with other bytes than the record
        gives for the entry."""
        commit = record.generated_by.commit[:12]
        now = self.stack.analysis(identified.output.analysis).outputs[identified.output.id]
        was = then.context.stack.analysis(then.output.analysis).outputs[then.output.id]
        changes: list[str] = []
        stale: list[str] = []
        assert now.recipe is not None and was.recipe is not None  # a result's output's
        if now.recipe.command != was.recipe.command:
            changes.append(f"its recipe's command isn't the one it had at {commit}")
        if now.inputs != was.inputs:
            changes.append(
                f"its inputs are {_listed(now.inputs)}, in that order, where they were "
                f"{_listed(was.inputs)} at {commit}"
            )
        if set(now.decisions) != set(was.decisions):
            changes.append(
                f"its decisions are {_listed(now.decisions)}, where they were "
                f"{_listed(was.decisions)} at {commit}"
            )
        if now.format != was.format:
            changes.append(f"its format is `{now.format}`, where it was `{was.format}` at {commit}")
        universe = identified.universe
        selection = None if universe is None else self.context.selections[universe]
        before = selected(then.context.written[then.output], then.selection)
        for written, option in selected(self.context.written[identified.output], selection).items():
            if written in before and before[written] != option:
                assert universe is not None  # an output with one result lists no decisions
                changes.append(
                    f"`{written}` selects {_option(option)} in `{universe.id}`, where it "
                    f"selected {_option(before[written])} at {commit}"
                )
        recorded = {item.entry: item for item in record.generated_by.inputs}
        listed = {  # the output's entries at that commit, by how each is written
            entry.written: entry
            for entry in then.context.written[then.output]
            if entry.field == "inputs"
        }
        for (entry, through), source in zip(
            reads(self.context, identified), result.inputs, strict=True
        ):
            item = recorded.get(source.entry)
            if item is None:  # an entry its output didn't list at that commit: a change above
                continue
            earlier = listed.get(entry.written)
            read_then = (
                None if earlier is None else then.context.meaning.through(earlier, then.universe)
            )
            changes.extend(
                _switched(source.entry, through, read_then, self.context, then.context, commit)
            )
            if source.result is None:
                path = input_path(self.stack, through.target)
                if read_then is None:  # an entry its output didn't list then: a change above
                    continue
                if read_then.target.kind != "input":
                    changes.append(f"`{source.entry}` read no input at {commit}")
                elif not self._same(through.target, path, then, read_then.target):
                    changes.append(
                        f"the content of `{source.entry}`, {path}, has changed since {commit}"
                    )
                continue
            status = statuses[source.result]
            made = status.record
            remade = made is not None and hashing.recorded(made) != hashing.recorded(item)
            if status.state != "unchanged" or remade:
                stale.append(source.entry)
        return changes, stale

    def _same(self, now: Element, path: str, then: _Then, was: Element) -> bool:
        """Whether the input `now`, at `path`, holds what the input `was` held at the commit of
        `then`, by git's object for each: the file's own, or where a stand-in is there now, the
        file of that stand-in, such as DVC's `<path>.dvc`. What a recipe read at that commit is
        the file git holds there. An input of the working tree with uncommitted changes counts
        as changed. Nothing is hashed, and of a commit only its trees are read."""
        standin = self._where(now.analysis, path).standin
        tracked = (lambda each: each) if standin is None else standin.place
        reader = then.context.stack.analyses[was.analysis].reader
        assert isinstance(reader, CommitReader)  # the stack there is read at a commit
        before = reader.oid(tracked(input_path(then.context.stack, was)))
        if before is None:
            return False
        member = self.stack.analyses[now.analysis]
        if isinstance(member.reader, CommitReader):
            return member.reader.oid(tracked(path)) == before
        repo = member.reader.repo
        assert repo is not None  # NOT_IN_REPOSITORY
        if repo not in self._heads:
            head = repo.head()
            self._heads[repo] = (
                None
                if head is None
                else (CommitReader(repo, head, None, self.remotes), repo.changed())
            )
        found = self._heads[repo]
        if found is None:
            return False
        head_reader, changed = found
        return tracked(path) not in changed and head_reader.oid(tracked(path)) == before

    def _where(self, analysis: Identity, path: str) -> Found:
        """What is at `path`, an input of `analysis`: looked at once, however many results read
        it."""
        if (analysis, path) not in self._seen:
            reader = self.stack.analyses[analysis].reader
            self._seen[analysis, path] = standins.look(reader, path, self.standins)
        return self._seen[analysis, path]

    def _look(self, analysis: Identity, path: str) -> tuple[Found, hashing.Digest | None]:
        """What is at `path`, a file of `analysis`, an input's or a result's bytes, and its
        content's digest: looked at once, however many results read it."""
        if (analysis, path) not in self._found:
            reader = self.stack.analyses[analysis].reader
            found = standins.look(reader, path, self.standins)
            self._found[analysis, path] = found, hashing.content(reader, path, found)
        return self._found[analysis, path]

    def inputs(self, resolved: Resolved) -> dict[str, Bytes]:
        """Where the content of each input of the resolved analysis is, by the input's ref."""
        inputs: dict[str, Bytes] = {}
        identities = sorted(resolved.keys, key=resolved.keys.__getitem__)
        for analysis, identity in zip(resolved.analysis.analyses, identities, strict=True):
            for input_ in analysis.inputs:
                element = Element(identity, "input", input_.ref.rpartition(".")[2])
                found = self._where(identity, input_path(self.stack, element))
                inputs[input_.ref] = Bytes("present" if found.here else "absent", found.kept_by)
        return inputs

    def _bytes(
        self, member: Member, place: Place, record: ProvenanceRecord | None
    ) -> tuple[Bytes, tuple[Diagnostic, ...]]:
        """Where the bytes are at `place`, against `record`, the result's record there or None
        where it has none, and `ABSENT_RESULT` where neither they nor a stand-in for them is
        there and it has one."""
        found, digest = self._look(member.identity, place.bytes)
        if record is None:  # no recorded bytes, so absent, but no ABSENT_RESULT
            return Bytes("absent", found.kept_by), ()
        if digest == hashing.recorded(record):
            return Bytes("present" if found.here else "absent", found.kept_by), ()
        if digest is None and found.standin is not None:
            # A stand-in that gives no hash is taken to stand for the recorded bytes.
            return Bytes("absent", found.kept_by), ()
        if found.here:
            message = f"the bytes at {place.bytes} aren't the ones its record gives"
        elif found.standin is not None:
            message = (
                f"the {found.standin.name} stand-in at {place.bytes} is for other bytes than "
                "the ones its record gives"
            )
        else:
            message = f"no file is at {place.bytes}, the result's default place"
        at = _location(member, place.bytes)
        return Bytes("absent", found.kept_by), (
            self.catalogue.diagnostic("ABSENT_RESULT", message, at),
        )


def _switched(
    entry: str, now: Through, then: Through | None, here: Context, was: Context, commit: str
) -> list[str]:
    """What has changed, since `commit`, of the switches `entry` reads through, `now` and `then`
    as the stacks `here` and `was` have them: which switches it reads through, each one's
    decision, the option selected for it where it is read, and the case it takes (Results *made
    from*), whatever bytes result. Compared step by step, up to the first whose switch, decision
    or case differs, after which the steps follow other cases."""
    if then is None:
        if not now.steps:
            return []
        return [
            f"`{entry}` reads through {_switches(now.steps)}, where what it read at {commit} isn't "
            "determined there"
        ]
    other = (
        f"`{entry}` reads through {_switches(now.steps)}, where it read through "
        f"{_switches(then.steps)} at {commit}"
    )
    changes: list[str] = []
    for step, before in zip(now.steps, then.steps, strict=False):
        if _which(step) != _which(before):
            return [*changes, other]
        decision = here.stack.switches[step.switch].decision.written
        earlier = was.stack.switches[before.switch].decision.written
        if decision != earlier:
            return [
                *changes,
                f"`{step.switch.id}` switches on `{decision}`, where it switched on `{earlier}` at "
                f"{commit}",
            ]
        if step.option != before.option:
            changes.append(
                f"`{step.switch.id}` switches on `{decision}`, which selects `{step.option}` in "
                f"`{step.universe.id}`, where it selected `{before.option}` at {commit}"
            )
        elif step.case.written != before.case.written:
            changes.append(
                f"`{step.switch.id}`'s case for `{step.option}` is `{step.case.written}`, where it "
                f"was `{before.case.written}` at {commit}"
            )
        if step.case.written != before.case.written:
            return changes  # the steps after follow other cases
    if len(now.steps) != len(then.steps):
        changes.append(other)
    return changes


def _switches(steps: tuple[Step, ...]) -> str:
    """The switches of `steps`, in order, or that there are none."""
    return " then ".join(f"`{step.switch.id}`" for step in steps) or "no switch"


def _which(step: Step) -> tuple[str, str]:
    """A switch, by its analysis's folder and its id, as one stack and another bound at an
    earlier commit both know it."""
    return step.switch.analysis.folder, step.switch.id


def _worst(states: Iterable[State]) -> State:
    """The worst of `states`, `missing` then `stale`; `missing` where there are none."""
    found = set(states)
    return next((state for state in _WORST if state in found), "missing")


def _location(member: Member, path: str) -> Location:
    """The file at `path` in `member`'s tree, and the commit and remote it is read at."""
    return Location(path, "", None, None, None, member.identity.commit, member.url)


def _listed(items: Iterable[str]) -> str:
    """`[a, b]`, each in backticks; `none` for no item."""
    found = [f"`{item}`" for item in items]
    return f"[{', '.join(found)}]" if found else "none"


def _option(option: str | None) -> str:
    return "nothing" if option is None else f"`{option}`"
