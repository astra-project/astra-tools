"""resolve(): a valid stack as its resolved analysis (`astra.model.resolved_analysis`).

Everything the model holds is worked out here, from what `universes.py` derives of the stack
(`rules.context.Context`): each analysis under its key, each element under its ref, each
universe's selection, what each evidence cites, and the results in scope, each after every
result it reads, with where it is kept, what each entry of its output's `inputs` reads and its
command as it runs.

A result is kept in the folder of the analysis that declares its output (`universes.place`).
One read at a commit may have been recorded before results were kept so: where that folder
holds no record of it at its commit, the record an earlier revision kept at the root of its
repository, under the aliases that led to its analysis, is the one read, with the bytes beside
it (Results *place*).

The model also notes what an author may want to tidy, though it breaks no rule a validator
checks: a pin that names another repository's universe only because its own root has no entry
of that id; an output with no result in scope; an output, or a switch that nothing reads, that
a switch leaves unbuilt in a universe, as it has no case there for the option its decision
selects (Elements *switch*); and a command that names a path outside its analysis's folder, or
inside an analysis below it, which is the runner layer's `CODE_OUTSIDE_ANALYSIS`, found here as
only the command's template tells a path it names from one a placeholder gives.

Only a valid stack resolves: one that breaks a `MUST` has no results to give (`read`). The
checker and the history read files the model only names, so `Resolved` keeps, behind the model,
what it was worked out of.
"""

from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, Member, Resolution, Stack
from astra._internal.analysis.universes import (
    At,
    Place,
    Run,
    Selection,
    Through,
    own_universes,
    place,
)
from astra._internal.analysis.validate import validated
from astra._internal.documents import document
from astra._internal.documents.grammar import TEMPLATE, fill
from astra._internal.sources import paths
from astra._internal.sources.reader import analysis_below, worktree
from astra._internal.sources.remote import Remotes
from astra.errors import InvalidAnalysisError
from astra.model.diagnostic import Diagnostic
from astra.model.resolved_analysis import (
    Analysis,
    AuthoredReference,
    Commit,
    Decision,
    Evidence,
    EvidenceBinding,
    Input,
    Insight,
    Option,
    Output,
    ResolvedAnalysis,
    Result,
    Source,
    Switch,
    Universe,
)


@dataclass(frozen=True)
class Scoped:
    """What is behind a result of the model: its output and its universe, None for one built
    once, as the stack knows them, and where it is kept, each path from the top of the tree its
    output's analysis is read in."""

    output: Element
    universe: Element | None
    place: Place

    @property
    def at(self) -> At:
        return self.output, self.universe


@dataclass(frozen=True)
class Resolved:
    """A valid stack, resolved: the model, and what it was worked out of."""

    context: Context
    analysis: ResolvedAnalysis
    keys: Mapping[Identity, str]  # each analysis's key in the model
    scope: Mapping[str, Scoped]  # behind each result, by id, in the results' order

    def id(self, at: At) -> str:
        """The id of the result in scope of an output in a universe, or once."""
        return _id(self.keys, at)


def read(
    path: str | os.PathLike[str] | None, remotes: Remotes, *, commits: str | None = None
) -> Resolved:
    """The analysis whose folder is `path`, the current folder by default, resolved: read in the
    working tree of the git repository that holds it, with `commits` as `resolve` takes it.
    Raises NoAnalysisError where there is no analysis, InvalidAnalysisError where the analysis
    breaks a `MUST`, GitError where git can't be run, CacheError where the cache can't be used,
    and OSError where a file can't be read."""
    report, context = validated(*worktree(path), remotes)
    if not report.valid:
        raise InvalidAnalysisError(report)
    assert context is not None  # a valid analysis has a stack
    return resolve(context, commits=commits)


def resolve(context: Context, *, commits: str | None = None) -> Resolved:
    """The stack of `context`, a valid one, resolved. `commits`, a folder from the folder of the
    analysis asked for, is where a runner puts the files it gives a recipe from another commit,
    each at `<commits>/<commit id>/<its path in that commit's tree>`: given it, a result that
    reads such a file has a command, in which its placeholder gives that path."""
    stack = context.stack
    keys = _keys(stack)
    ordered = {_id(keys, at): Scoped(*at, _place(context, at)) for at in _ordered(context)}
    builder = _Builder(context, keys, {scoped.at: scoped for scoped in ordered.values()}, commits)
    repo = stack.analyses[stack.root].reader.repo
    assert repo is not None  # NOT_IN_REPOSITORY
    analysis = ResolvedAnalysis(
        stack.analysis(stack.root).spec_version,
        repo.head(),
        tuple(builder.analysis(identity) for identity in sorted(keys, key=keys.__getitem__)),
        tuple(builder.result(scoped) for scoped in ordered.values()),
        tuple(_notes(context)),
    )
    return Resolved(context, analysis, keys, ordered)


def reads(context: Context, at: At) -> Iterator[tuple[Resolution, Through]]:
    """Each entry of the `inputs` of the output of `at`, a result in scope, in order, with what
    it reads through the case each switch on the way takes (`Meaning.through`): an input, or an
    output in the universe its result is read in."""
    output, universe = at
    for entry in context.written[output]:
        if entry.field == "inputs":
            through = context.meaning.through(entry, universe)
            assert through is not None  # what a result in scope of a valid stack reads is
            # determined
            yield entry, through


def input_path(stack: Stack, input_: Element) -> str:
    """The file of `input_`, as a path from the top of the tree its analysis is read in."""
    written = stack.analysis(input_.analysis).inputs[input_.id].path
    path = paths.join(input_.analysis.folder, written)
    assert path is not None  # INPUT_IN_ANOTHER_ANALYSIS
    return path


def selected(entries: tuple[Resolution, ...], selection: Selection | None) -> dict[str, str | None]:
    """Each entry of an output's `decisions`, among the addresses it writes (`entries`), as
    written, and the option `selection`, the effective selection of the universe its result is
    built in, selects for it; None where there is no selection, the entry names nothing or no
    option is selected, as only at a commit a record names, whose stack needn't be valid."""
    return {
        entry.written: None
        if selection is None or entry.element is None
        else min(selection.options(entry.element), default=None)
        for entry in entries
        if entry.field == "decisions"
    }


_UP = "^"
"""What a key ends with for the folder above the one it names: an analysis read at a commit
that no address reaches, as the root of a repository of which only a folder is declared."""


def _keys(stack: Stack) -> dict[Identity, str]:
    """Each analysis's key. One read as the root is has its address from the root, its folders
    joined by dots, "" for the root. One read at a commit has the shortest address that leads
    into its tree, from those, through an alias or a gitlink, then the folders from there to
    it, among equals the first in alphabetical order; and one above where that address leads,
    as the root of a repository of which only a folder is declared, has the key of the folder
    below it, then `^`."""
    here = stack.root.commit
    leads: dict[Identity, dict[str, Identity]] = {}  # where each name leads, from each folder

    def lead(owner: Identity, name: str, reached: Identity) -> None:
        leads.setdefault(owner, {})[name] = reached

    for member in stack.analyses.values():
        for id_, declaration in member.declarations.items():
            reached = declaration.reached
            if reached is not None and reached.commit != member.identity.commit:
                lead(member.identity, id_, reached)  # an alias that leaves its tree
        folder = member.identity.folder
        while folder:  # each folder of its tree that leads to it, by its name
            above = Identity(posixpath.dirname(folder), member.identity.commit)
            lead(above, posixpath.basename(folder), Identity(folder, member.identity.commit))
            folder = above.folder
    for resolution in stack.resolutions:
        current = resolution.file
        for hop in resolution.hops:
            if hop.reached is None:
                break
            if hop.declaration is None or hop.reached.commit != current.commit:
                # a folder's name, one that only groups analyses or a gitlink's included, or
                # an alias as above
                lead(current, hop.id, hop.reached)
            current = hop.reached
    chains: dict[Identity, tuple[str, ...]] = {
        identity: tuple(filter(None, identity.folder.split("/")))
        for identity in {*stack.analyses, *leads}
        if identity.commit == here
    }
    while True:
        found: dict[Identity, tuple[str, ...]] = {}

        def offer(target: Identity, chain: tuple[str, ...]) -> None:
            if target not in chains and (target not in found or _shorter(chain, found[target])):
                found[target] = chain

        for owner, chain in chains.items():
            for name, target in leads.get(owner, {}).items():
                offer(target, (*chain, name))
            if owner.commit != here and owner.folder and chain:
                above = Identity(posixpath.dirname(owner.folder), owner.commit)
                offer(above, (*chain[:-1], chain[-1] + _UP))
        if not found:
            break
        best = min(found.values(), key=_weight)
        chains |= {target: chain for target, chain in found.items() if chain == best}
    return {identity: ".".join(chains[identity]) for identity in stack.analyses}


def _weight(chain: tuple[str, ...]) -> tuple[int, int, tuple[str, ...]]:
    """A chain's place among the addresses that reach an analysis: the fewest steps up, then
    the shortest, then the first in alphabetical order."""
    return sum(name.count(_UP) for name in chain), len(chain), chain


def _shorter(chain: tuple[str, ...], other: tuple[str, ...]) -> bool:
    return _weight(chain) < _weight(other)


def _ordered(context: Context) -> list[At]:
    """The results in scope, each after every result it reads: no result of a valid stack reads
    itself (`OUTPUT_CYCLE`)."""
    scope = context.scope
    found: dict[At, None] = {}

    def visit(at: At) -> None:
        if at in found:
            return
        for _, through in reads(context, at):
            if through.target.kind == "output":
                visit((through.target, through.universe))
        found[at] = None

    for at in scope:
        visit(at)
    return list(found)


def _id(keys: Mapping[Identity, str], at: At) -> str:
    """A result's id: its address from the root, its output's analysis's key and its output's
    id, then `#` and its universe's own id for one built in a universe."""
    output, universe = at
    address = ".".join(filter(None, (keys[output.analysis], output.id)))
    return address if universe is None else f"{address}#{universe.id}"


def _place(context: Context, at: At) -> Place:
    """Where the result of `at` is kept: in the folder of the analysis that declares its
    output; or, for a result of a sub-analysis built in a universe and read at a commit whose
    folder holds no record of it there, where an earlier revision recorded it, at the root of
    its repository under a name its aliases gave it, if a record is there (Results *place*)."""
    output, universe = at
    stack, identity = context.stack, output.analysis
    own = place(stack, output, universe)
    if universe is None or not identity.folder or identity.commit == stack.root.commit:
        return own
    reader = stack.analyses[identity].reader

    def recorded(found: Place) -> bool:
        entry = reader.stat(found.record)
        return entry is not None and entry.kind == "file"

    if recorded(own):
        return own
    earlier = (place(stack, output, universe, name) for name in _earlier_names(stack, output))
    return next((found for found in earlier if recorded(found)), own)


def _earlier_names(stack: Stack, output: Element) -> Iterator[str]:
    """The names an earlier revision could give the results of `output`, a sub-analysis's: its
    id after the aliases of each chain of declarations, by `path` alone, that leads from the
    root of its repository to its analysis, through no analysis twice."""
    target = output.analysis

    def walk(current: Identity, chain: tuple[str, ...], seen: frozenset[Identity]) -> Iterator[str]:
        member = stack.analyses.get(current)
        for id_, declaration in (member.declarations if member is not None else {}).items():
            reached = declaration.reached
            if declaration.snapshot or reached is None or reached in seen:
                continue
            if reached == target:
                yield ".".join((*chain, id_, output.id))
            else:
                yield from walk(reached, (*chain, id_), seen | {reached})

    yield from walk(target.top, (), frozenset({target.top}))


def _from_start(stack: Stack, identity: Identity, path: str) -> str:
    """`path`, from the top of the tree `identity` is read in, as the model gives a path: from
    the folder of the analysis asked for, for a file read as it is; and as it is, in its
    commit's tree, for a file of an analysis read at another commit."""
    if identity.commit != stack.root.commit:
        return path or "."
    return posixpath.relpath(path or ".", stack.start.folder or ".")


class _Builder:
    """What builds the model's analyses and results: the stack, the names the model gives its
    analyses, and the results in scope."""

    def __init__(
        self,
        context: Context,
        keys: Mapping[Identity, str],
        scope: Mapping[At, Scoped],
        commits: str | None,
    ) -> None:
        self.context = context
        self.stack = context.stack
        self.keys = keys
        self.scope = scope
        self.commits = commits
        self.artifacts = {
            (entry.file, entry.pointer): entry
            for entry in self.stack.resolutions
            if entry.field == "artifact"
        }

    def ref(self, element: Element) -> str:
        """An element's ref: its analysis's key, its collection and its id."""
        return _ref(
            self.keys[element.analysis],
            "switches" if element.kind == "switch" else f"{element.kind}s",
            element.id,
        )

    def commit(self, identity: Identity) -> Commit | None:
        """The commit `identity` is read at, where that isn't the tree the root is read in."""
        if identity.commit == self.stack.root.commit:
            return None
        assert identity.commit is not None  # only the stack's own tree is a working tree
        return Commit(identity.commit, self.stack.analyses[identity].url)

    def analysis(self, identity: Identity) -> Analysis:
        stack, key = self.stack, self.keys[identity]
        member, written = stack.analyses[identity], stack.analysis(identity)
        return Analysis(
            key,
            _from_start(stack, identity, identity.folder),
            self.commit(identity),
            written.label,
            written.description,
            written.tags,
            {id_: self.keys[d.reached] for id_, d in member.declarations.items() if d.reached},
            tuple(
                Input(
                    _ref(key, "inputs", id_),
                    _from_start(
                        stack, identity, input_path(stack, Element(identity, "input", id_))
                    ),
                    each.label,
                    each.description,
                    each.tags,
                )
                for id_, each in written.inputs.items()
            ),
            tuple(
                Decision(
                    _ref(key, "decisions", id_),
                    tuple(
                        Option(
                            option_id,
                            option.label,
                            option.description,
                            option.tags,
                            option.excluded,
                            tuple(_ref(key, "prior_insights", cited) for cited in option.insights),
                        )
                        for option_id, option in each.options.items()
                    ),
                    each.label,
                    each.rationale,
                    each.tags,
                )
                for id_, each in written.decisions.items()
            ),
            tuple(
                self.output(Element(identity, "output", id_), each)
                for id_, each in written.outputs.items()
                if not each.is_switch
            ),
            self.insights(identity, "prior_insights", written.prior_insights),
            self.insights(identity, "findings", written.findings),
            tuple(
                self.universe(universe)
                for universe in (() if identity.folder else own_universes(stack, identity))
            ),
            tuple(
                self.switch(Element(identity, "switch", id_))
                for id_, each in written.outputs.items()
                if each.is_switch
            ),
        )

    def output(self, element: Element, written: document.Output) -> Output:
        assert written.type is not None and written.format is not None  # it isn't a switch
        assert written.recipe is not None
        decisions = dict.fromkeys(
            self.ref(entry.element)
            for entry in self.context.written[element]
            if entry.field == "decisions" and entry.element is not None
        )
        return Output(
            self.ref(element),
            written.type,
            written.format,
            written.label,
            written.description,
            written.tags,
            written.recipe.resources,
            tuple(decisions),
            tuple(
                self.reference(entry)
                for entry in self.context.written[element]
                if entry.field == "inputs"
            ),
        )

    def reference(self, entry: Resolution) -> AuthoredReference:
        assert entry.element is not None
        pin = self.context.pins.get(entry)
        return AuthoredReference(
            entry.written, self.ref(entry.element), self.ref(pin) if pin is not None else None
        )

    def switch(self, element: Element) -> Switch:
        switch = self.stack.switches[element]
        assert switch.decision.element is not None
        return Switch(
            self.ref(element),
            self.ref(switch.decision.element),
            {option: self.reference(entry) for option, entry in switch.cases.items()},
        )

    def universe(self, element: Element) -> Universe:
        """A universe, with the option it selects for each decision it uses, judged from its
        own repository's root: every one of them has one (`MISSING_DECISION`)."""
        written = self.stack.analysis(element.analysis).universes[element.id]
        selection = self.context.selections[element]
        assert selection is not None  # every universe of a valid stack has one
        chosen = {
            self.ref(decision): min(selection.options(decision))
            for decision in self.context.used(element)
        }
        return Universe(
            self.ref(element),
            dict(sorted(chosen.items())),
            written.label,
            written.description,
            written.tags,
        )

    def insights(
        self,
        identity: Identity,
        collection: str,
        written: Mapping[str, document.Insight],
    ) -> tuple[Insight, ...]:
        return tuple(
            Insight(
                _ref(self.keys[identity], collection, id_),
                "finding" if collection == "findings" else "prior_insight",
                each.claim,
                tuple(
                    self.evidence(
                        identity, (collection, id_, "evidence", index, "artifact"), evidence
                    )
                    for index, evidence in enumerate(each.evidence)
                ),
                each.label,
                each.description,
                each.scope,
                each.tags,
            )
            for id_, each in written.items()
        )

    def evidence(
        self, identity: Identity, pointer: tuple[str | int, ...], written: document.Evidence
    ) -> Evidence:
        bindings = self.bindings(identity, pointer) if written.artifact is not None else None
        cites = (
            None
            if bindings is None
            else tuple(
                dict.fromkeys(binding.result for binding in bindings if binding.result is not None)
            )
        )
        return Evidence(
            written.doi,
            written.version,
            cites,
            written.quote,
            written.location,
            written.artifact,
            bindings,
        )

    def bindings(
        self, identity: Identity, pointer: tuple[str | int, ...]
    ) -> tuple[EvidenceBinding, ...]:
        entry = self.artifacts[identity, pointer]
        element = entry.element
        assert element is not None
        universes: tuple[Element | None, ...] = (self.context.pins.get(entry),)
        if entry.pin is None and (element.kind == "switch" or element in self.context.per_universe):
            universes = own_universes(self.stack, self.stack.root)
        found = []
        for universe in universes:
            through = self.context.meaning.through(entry, universe)
            found.append(
                EvidenceBinding(
                    self.ref(universe) if universe is not None else None,
                    self.ref(through.target) if through is not None else None,
                    self.ref(through.universe)
                    if through is not None and through.universe is not None
                    else None,
                    self.id((through.target, through.universe)) if through is not None else None,
                )
            )
        return tuple(found)

    def id(self, at: At) -> str | None:
        """The id of the result of `at`; None where none is in scope."""
        return _id(self.keys, at) if at in self.scope else None

    def result(self, scoped: Scoped) -> Result:
        """A result in scope, with what each entry of its output's `inputs` reads and, where its
        recipe runs on files read as the root is, its command as it runs: where it reads a file
        at another commit too, only given the folder a runner puts such files in."""
        stack, output = self.stack, scoped.output
        folder = output.analysis.folder or "."  # where its recipe runs: its output's analysis's
        here = {output.analysis.commit}
        sources: list[Source] = []
        given: dict[str, str] = {}
        for entry, through in reads(self.context, scoped.at):
            target = through.target
            if target.kind == "input":
                sources.append(Source(entry.written, input=self.ref(target)))
                path = input_path(stack, target)
            else:
                read = self.scope[target, through.universe]
                sources.append(Source(entry.written, result=_id(self.keys, read.at)))
                path = read.place.bytes
            read_at = target.analysis.commit
            if read_at not in (None, stack.root.commit) and self.commits is not None:
                # Where the runner puts it: under the folder asked for, in the working tree.
                path = posixpath.join(stack.start.folder, self.commits, read_at, path)
            else:
                here.add(read_at)
            given[entry.written] = posixpath.relpath(path, folder)
        command = None
        if here == {stack.root.commit}:
            recipe = stack.analysis(output.analysis).outputs[output.id].recipe
            assert recipe is not None  # a result's output isn't a switch
            selection = (
                None if scoped.universe is None else self.context.selections[scoped.universe]
            )
            command = fill(
                recipe.command,
                inputs=given,
                decisions=selected(self.context.written[output], selection),
                output=posixpath.relpath(scoped.place.bytes, folder),
            )
        return Result(
            _id(self.keys, scoped.at),
            self.ref(output),
            scoped.place.address,
            _from_start(stack, output.analysis, scoped.place.record),
            _from_start(stack, output.analysis, scoped.place.bytes),
            None if scoped.universe is None else self.ref(scoped.universe),
            tuple(sources),
            command,
            self.commit(output.analysis),
        )


def _ref(key: str, collection: str, id_: str) -> str:
    return ".".join(filter(None, (key, collection, id_)))


def _notes(context: Context) -> Iterator[Diagnostic]:
    """What the model notes, each about a file read as the root is, which an author can edit."""
    stack = context.stack
    editable = [
        (member, analysis)
        for member, analysis in stack.determined()
        if member.identity.commit == stack.root.commit
    ]
    run = context.run
    assert run is not None  # the root's file of a valid stack is a valid document
    yield from _fallback_pins(context, {entry for entry, _ in run.reads})
    yield from _out_of_scope(context, {output for output, _ in context.scope}, editable)
    yield from _not_built(context, run)
    yield from _outside_folder(context, editable)


Editable = list[tuple[Member, document.Analysis]]
"""The analyses read as the root is, with their content."""


def _note(
    context: Context, code: str, message: str, file: Identity, *pointer: str | int
) -> Diagnostic:
    """One of astra-tools' own notes, which no rule of the specification stands behind."""
    return Diagnostic(code, "note", message, context.at(file, pointer))


def _fallback_pins(context: Context, read: set[Resolution]) -> Iterator[Diagnostic]:
    """`FALLBACK_PIN`: each pin a result in scope or the root's evidence reads through (`read`),
    in a file read as the root is, that names another repository's universe only because the
    root of its own has no entry of its id, so that adding one would change what it names."""
    stack = context.stack
    for entry, universe in context.pins.items():
        file = entry.file
        if universe is None or file.commit != stack.root.commit or entry not in read:
            continue
        assert entry.pin is not None  # `pins` holds only pinned references
        if entry.pin in (stack.universes(file.commit) or {}):
            continue
        message = (
            f"`{entry.written}` names {context.named([universe], file)} only because the "
            f"root of this repository has no universe `{entry.pin}`: adding one, or an import "
            "of that id, would change what it names"
        )
        yield _note(context, "FALLBACK_PIN", message, file, *entry.pointer)


def _out_of_scope(
    context: Context, scoped: set[Element], editable: Editable
) -> Iterator[Diagnostic]:
    """`OUT_OF_SCOPE`: each output other than a switch of an analysis read as the root is with
    no result in scope: an output of another analysis that no result in scope reads and the
    root's evidence doesn't cite; one of the root's that only a case of its own switches names,
    so that it is in scope only where something in scope reads it (Results *results in scope*);
    or another of the root's, built in none of its universes, as where it is built per universe
    and the root has none. A check never covers it, and no universe is judged on what it uses."""
    stack = context.stack
    cased: dict[Element, Element] = {}  # each of the root's outputs a case of its own names
    for entry in stack.resolutions:
        if entry.field == "case" and entry.file == stack.root and entry.element is not None:
            assert entry.owner is not None  # the switch whose case it is
            cased.setdefault(entry.element, entry.owner)
    for member, analysis in editable:
        for id_, output in analysis.outputs.items():
            element = Element(member.identity, "output", id_)
            if output.is_switch or element in scoped:
                continue
            switch = cased.get(element)
            if member.identity != stack.root:
                why = "no result in scope reads it and the root's evidence doesn't cite it"
            elif switch is not None:
                why = (
                    f"only a case of `{switch.id}` names it, so it is in scope only where "
                    "something in scope reads it, and nothing does"
                )
            elif not own_universes(stack, stack.root):
                why = "it is built per universe and the root has no universes"
            else:
                why = "it is built in none of the root's universes"
            message = f"`{id_}` has no result in scope: {why}, so a check never covers it"
            yield _note(context, "OUT_OF_SCOPE", message, member.identity, "outputs", id_)


def _not_built(context: Context, reached: Run) -> Iterator[Diagnostic]:
    """`NOT_BUILT`: each output other than a switch that the root's run reaches in a universe
    where it isn't built, and each switch it reaches there that nothing it reaches reads there,
    as one it starts from does (Results *results in scope*), as a switch on the way, maybe that
    one, has no case there for the option its decision selects (Elements *switch*; Results
    *built*): one note for each output or switch, switch and option, at the entry of `outputs`,
    with the universes. A switch that something reached reads there is left to the note on its
    reader."""
    read = {(entry.element, at) for entry, at in reached.reads if entry.field in ("inputs", "case")}
    found: dict[tuple[Element, Element, str], list[Element]] = {}
    for element, universe in reached.reached:
        if universe is None or (element.kind == "switch" and (element, universe) in read):
            continue
        cause = context.meaning.cause(element, universe)
        if cause is not None:
            found.setdefault((element, cause.switch, cause.option), []).append(universe)
    for (output, switch, option), universes in found.items():
        whose = "" if switch.analysis == output.analysis else f" of `{switch.analysis}`"
        which = "it" if switch == output else f"`{switch.id}`{whose}"
        message = (
            f"`{output.id}` isn't built in {context.named(universes, output.analysis)}: "
            f"{which} has no case there for `{option}`, the option its decision selects"
        )
        yield _note(context, "NOT_BUILT", message, output.analysis, "outputs", output.id)


def _outside_folder(context: Context, editable: Editable) -> Iterator[Diagnostic]:
    """`CODE_OUTSIDE_ANALYSIS`: each command of an analysis read as the root is that names a
    path climbing out of the analysis's folder, where the recipe runs, or one inside a folder
    below it that holds an `astra.yaml` of its own: the code a recipe runs is tracked in its
    analysis's folder, outside every analysis below it, or its output's inputs give it."""
    for member, analysis in editable:
        folder = member.identity.folder
        for id_, output in analysis.outputs.items():
            if output.recipe is None:  # a switch runs nothing
                continue
            named: list[str] = []
            for path in _paths(output.recipe.command):
                inside = paths.join("", path)  # tidied, from the folder; None where it climbs out
                if inside is None:
                    named.append(f"`{path}`, outside its analysis's folder")
                elif (inner := analysis_below(member.reader, folder, inside)) is not None:
                    named.append(f"`{path}`, inside `{inner}`, which holds an analysis of its own")
            if not named:
                continue
            message = (
                f"the command names {'; '.join(named)}: a recipe should run only code tracked in "
                "its analysis's folder, outside every folder below it that holds an analysis of "
                "its own, or that its output's inputs give it"
            )
            at = context.at(member.identity, ("outputs", id_, "recipe", "command"))
            yield context.diagnostic("CODE_OUTSIDE_ANALYSIS", message, at)


_WORD = re.compile(r"[^\s=:;&|<>()'\"`,]+")
"""A run of characters that can make up a path in a shell command: what lies between blanks,
quotes, `=` and `:` (as in `--flag=path` and `PYTHONPATH=a:b`), and the shell's operators."""


def _paths(command: str) -> list[str]:
    """Each path `command` names outside its placeholders, once, read from the left. A path
    from a placeholder starts elsewhere, and an absolute path names no folder of the analysis,
    so neither is read."""
    marked = TEMPLATE.sub(lambda match: "\0" if match[1] is not None else match[0][0], command)
    found: list[str] = []
    for word in _WORD.findall(marked):
        if "\0" not in word and not word.startswith("/") and word not in found:
            found.append(word)
    return found
