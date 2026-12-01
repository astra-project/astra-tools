"""resolve(): a valid stack as its resolved analysis (`astra.model.resolved_analysis`).

Everything the model holds is worked out here, from what `universes.py` derives of the stack
(`rules.context.Context`): each `astra.yaml` under its canonical address, each element under its
ref, each universe's selections, what each evidence cites, and the results, each after every
result it reads, with its place, what each entry of its output's `inputs` reads and its command
as it runs.

The model also notes what an author may want to tidy, though it breaks no rule a validator
checks: an output of the analysis or of a sub-analysis that has no result in a universe of the
analysis, as a switch on the way has no case there for the option its decision selects, or none
at all, as it has results per universe and the analysis has no universes; and a command that
names a path outside the folder of its `astra.yaml`, or inside a sub-analysis's folder, which is
the runner layer's `CODE_OUTSIDE_ANALYSIS`, found here as only the command's template tells a
path it names from one a placeholder gives.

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
from astra._internal.analysis.universes import At, Selection, Through, own_universes, parts, place
from astra._internal.analysis.validate import validated
from astra._internal.documents import document
from astra._internal.documents.grammar import TEMPLATE, fill
from astra._internal.sources import paths
from astra._internal.sources.reader import worktree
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
    Place,
    ResolvedAnalysis,
    Result,
    Source,
    Switch,
    Universe,
)


@dataclass(frozen=True)
class Resolved:
    """A valid stack, resolved: the model, and what it was worked out of."""

    context: Context
    analysis: ResolvedAnalysis
    keys: Mapping[Identity, str]  # each `astra.yaml`'s key in the model
    results: Mapping[str, At]  # behind each result, by id, in the results' order


def read(
    path: str | os.PathLike[str] | None, remotes: Remotes, *, commits: str | None = None
) -> Resolved:
    """The analysis in the folder `path`, the current folder by default, resolved: read in the
    working tree of the git repository that holds it, from its top, with `commits` as `resolve`
    takes it. Raises NoAnalysisError where there is no analysis, InvalidAnalysisError where the
    analysis breaks a `MUST`, GitError where git can't be run, CacheError where the cache can't
    be used, and OSError where a file can't be read."""
    report, context = validated(worktree(path), remotes)
    if not report.valid:
        raise InvalidAnalysisError(report)
    assert context is not None  # a valid analysis has a stack
    return resolve(context, commits=commits)


def resolve(context: Context, *, commits: str | None = None) -> Resolved:
    """The stack of `context`, a valid one, resolved. `commits`, a folder from the analysis's
    folder, is where a runner puts the files it gives a recipe from another commit, each at
    `<commits>/<commit id>/<its path in that commit's tree>`: given it, a result that reads such
    a file has a command, in which its placeholder gives that path."""
    stack = context.stack
    keys = context.keys
    ordered = _ordered(context)
    ids = {at: _id(stack, keys, at) for at in ordered}
    builder = _Builder(context, keys, ids, commits)
    repo = stack.analyses[stack.root].reader.repo
    assert repo is not None  # NOT_IN_REPOSITORY
    analysis = ResolvedAnalysis(
        stack.analysis(stack.root).spec_version,
        repo.head(),
        tuple(builder.analysis(identity) for identity in sorted(keys, key=keys.__getitem__)),
        tuple(builder.result(at) for at in ordered),
        tuple(_notes(context)),
    )
    return Resolved(context, analysis, keys, {ids[at]: at for at in ordered})


def reads(context: Context, result: At) -> Iterator[tuple[Resolution, Through]]:
    """Each entry of `result`'s output's `inputs`, in order, with what it reads through the case
    each switch on the way takes (`Meaning.through`): an input, or an output in the universe its
    result is read in."""
    output, universe = result
    for entry in context.written[output]:
        if entry.field == "inputs":
            through = context.meaning.through(entry, universe)
            assert through is not None  # what a result of a valid stack reads is determined
            yield entry, through


def input_path(stack: Stack, input_: Element) -> str:
    """The file of `input_`, as a path from the top of the tree its file is read in."""
    written = stack.analysis(input_.analysis).inputs[input_.id].path
    path = paths.join(input_.analysis.folder, written)
    assert path is not None  # MISPLACED_INPUT
    return path


def selected(entries: tuple[Resolution, ...], selection: Selection | None) -> dict[str, str | None]:
    """Each entry of an output's `decisions`, among the addresses it writes (`entries`), as
    written, and the option `selection`, the selections of its result's universe, selects for
    it; None where there is no selection, the entry names nothing or no option is selected, as
    only at a commit a record names, whose stack needn't be valid."""
    return {
        entry.written: None
        if selection is None or entry.element is None
        else min(selection.options(entry.element), default=None)
        for entry in entries
        if entry.field == "decisions"
    }


def _ordered(context: Context) -> list[At]:
    """The results, each after every result it reads: no result of a valid stack reads itself
    (`OUTPUT_CYCLE`)."""
    found: dict[At, None] = {}

    def visit(at: At) -> None:
        if at in found:
            return
        for _, through in reads(context, at):
            if through.target.kind == "output":
                visit((through.target, through.universe))
        found[at] = None

    for at in context.results:
        visit(at)
    return list(found)


def _id(stack: Stack, keys: Mapping[Identity, str], result: At) -> str:
    """A result's id: its address, after the key of its output's `astra.yaml` and a colon where
    that isn't the analysis's."""
    address, key = place(stack, result).address, keys[result[0].analysis]
    return f"{key}:{address}" if key else address


def _path(path: str) -> str:
    """`path`, from the top of the tree it is read in, as the model gives a path."""
    return path or "."


class _Builder:
    """What builds the model's analyses and results: the stack, and the names the model gives
    its `astra.yaml`s and results."""

    def __init__(
        self,
        context: Context,
        keys: Mapping[Identity, str],
        ids: Mapping[At, str],
        commits: str | None,
    ) -> None:
        self.context = context
        self.stack = context.stack
        self.keys = keys
        self.ids = ids
        self.commits = commits
        self.artifacts = {
            (entry.file, entry.pointer): entry
            for entry in self.stack.resolutions
            if entry.field == "artifact"
        }

    def ref(self, element: Element) -> str:
        """An element's ref: its file's key, its collection and its id."""
        collection = "switches" if element.kind == "switch" else f"{element.kind}s"
        return _ref(self.keys[element.analysis], collection, element.id)

    def commit(self, identity: Identity) -> Commit | None:
        """The commit `identity` is read at, where that isn't the working tree."""
        if identity.commit == self.stack.root.commit:
            return None
        assert identity.commit is not None  # only the analysis's own tree is a working tree
        return Commit(identity.commit, self.stack.analyses[identity].url)

    def analysis(self, identity: Identity) -> Analysis:
        stack, key = self.stack, self.keys[identity]
        member, written = stack.analyses[identity], stack.analysis(identity)
        return Analysis(
            key,
            _path(identity.folder),
            self.commit(identity),
            written.label,
            written.description,
            written.tags,
            {id_: self.keys[d.reached] for id_, d in member.declarations.items() if d.reached},
            tuple(
                Input(
                    _ref(key, "inputs", id_),
                    _path(input_path(stack, Element(identity, "input", id_))),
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
            ),
            self.insights(identity, "prior_insights", written.prior_insights),
            self.insights(identity, "findings", written.findings),
            tuple(self.universe(universe) for universe in own_universes(stack, identity)),
            tuple(self.switch(Element(identity, "switch", id_)) for id_ in written.switches),
        )

    def output(self, element: Element, written: document.Output) -> Output:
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
            entry.written, self.ref(entry.element), None if pin is None else self.ref(pin)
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
        """A universe, with the option it selects for each decision of its analysis and of its
        sub-analyses: every one of them has one (`MISSING_DECISION`)."""
        written = self.stack.analysis(element.analysis).universes[element.id]
        selection = self.context.selections[element]
        assert selection is not None  # every universe of a valid stack has one
        chosen = {
            self.ref(decision): min(selection.options(decision))
            for member in parts(self.stack, element.analysis)
            if member.analysis is not None
            for decision in (
                Element(member.identity, "decision", id_) for id_ in member.analysis.decisions
            )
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
        if written.artifact is None:
            return Evidence(
                written.doi, written.version, quote=written.quote, location=written.location
            )
        entry = self.artifacts[identity, pointer]
        assert entry.element is not None  # an `artifact` of a valid stack names an output
        bindings = self.bindings(entry)
        cites = tuple(dict.fromkeys(b.result for b in bindings if b.result is not None))
        return Evidence(
            cites=cites,
            quote=written.quote,
            location=written.location,
            artifact=written.artifact,
            output=self.ref(entry.element),
            bindings=bindings,
        )

    def bindings(self, entry: Resolution) -> tuple[EvidenceBinding, ...]:
        """What `entry`, an `artifact`, cites (Results *Evidence*): its pin's universe's result;
        without a pin, an output with results per universe's result in each universe of the
        analysis at the top of the file's repository; or an output's one result."""
        element = entry.element
        assert element is not None
        universes: tuple[Element | None, ...] = (self.context.pins.get(entry),)
        if entry.pin is None and element in self.context.per_universe:
            universes = own_universes(self.stack, entry.file.top)
        return tuple(
            EvidenceBinding(
                None if universe is None else self.ref(universe),
                self.ids.get((element, universe)),
            )
            for universe in universes
        )

    def result(self, at: At) -> Result:
        """A result, with what each entry of its output's `inputs` reads and, where its recipe
        runs on files of the working tree, its command as it runs: where it reads a file at
        another commit too, only given the folder a runner puts such files in."""
        stack, (output, universe) = self.stack, at
        folder = output.analysis.folder or "."  # where its recipe runs: its output's file's
        own = place(stack, at)
        result_commit = self.commit(output.analysis)
        runnable = result_commit is None
        sources: list[Source] = []
        given: dict[str, str] = {}
        for entry, through in reads(self.context, at):
            target = through.target
            input_ref = result_id = None
            if target.kind == "input":
                input_ref = self.ref(target)
                path = input_path(stack, target)
            else:
                read = (target, through.universe)
                result_id = self.ids[read]
                path = place(stack, read).bytes
            commit = self.commit(target.analysis)
            staged_path = None
            if result_commit is None and commit is not None:
                if self.commits is None:
                    runnable = False
                else:
                    staged_path = posixpath.join(self.commits, commit.id, path)
            sources.append(Source(entry.written, path, input_ref, result_id, commit, staged_path))
            given[entry.written] = posixpath.relpath(staged_path or path, folder)
        command = None
        if runnable:
            recipe = stack.analysis(output.analysis).outputs[output.id].recipe
            selection = None if universe is None else self.context.selections[universe]
            command = fill(
                recipe.command,
                inputs=given,
                decisions=selected(self.context.written[output], selection),
                output=posixpath.relpath(own.bytes, folder),
            )
        return Result(
            self.ids[at],
            self.ref(output),
            Place(own.address, _path(own.record), _path(own.bytes)),
            None if universe is None else self.ref(universe),
            tuple(sources),
            command,
            result_commit,
        )


def _ref(key: str, collection: str, id_: str) -> str:
    return ".".join(filter(None, (key, collection, id_)))


def _notes(context: Context) -> Iterator[Diagnostic]:
    """What the model notes, each about a file of the working tree, which an author can edit."""
    editable = [
        (member, member.analysis)
        for member in parts(context.stack, context.stack.root)
        if member.analysis is not None
    ]
    yield from _no_result(context, editable)
    yield from _outside_folder(context, editable)


Editable = list[tuple[Member, document.Analysis]]
"""The `astra.yaml`s of the working tree, with their content."""


def _no_result(context: Context, editable: Editable) -> Iterator[Diagnostic]:
    """`NO_RESULT`: each output of the working tree with results per universe that has no result
    in a universe of the analysis, as a switch on the way has no case there for the option its
    decision selects (Elements *switch*), one note for each output, switch and option, with the
    universes; or that has none at all, as the analysis has no universes."""
    stack = context.stack
    universes = own_universes(stack, stack.root)
    for member, analysis in editable:
        for id_ in analysis.outputs:
            output = Element(member.identity, "output", id_)
            if output not in context.per_universe:
                continue
            if not universes:
                message = (
                    f"`{id_}` has results per universe, and the analysis has no universes: it "
                    "has no result"
                )
                yield _note(context, "NO_RESULT", message, output)
                continue
            found: dict[tuple[Element, str], list[Element]] = {}
            for universe in universes:
                cause = context.meaning.cause(output, universe)
                if cause is not None:
                    found.setdefault((cause.switch, cause.option), []).append(universe)
            for (switch, option), where in found.items():
                whose = (
                    ""
                    if switch.analysis == output.analysis
                    else f" of {context.spelled(switch.analysis)}"
                )
                message = (
                    f"`{id_}` has no result in {context.named(where, output.analysis)}: "
                    f"`{switch.id}`{whose} has no case there for `{option}`, the option its "
                    "decision selects"
                )
                yield _note(context, "NO_RESULT", message, output)


def _note(context: Context, code: str, message: str, output: Element) -> Diagnostic:
    """One of astra-tools' own notes, which no rule of the specification stands behind, at an
    entry of `outputs`."""
    return Diagnostic(code, "note", message, context.at(output.analysis, ("outputs", output.id)))


def _outside_folder(context: Context, editable: Editable) -> Iterator[Diagnostic]:
    """`CODE_OUTSIDE_ANALYSIS`: each command of the working tree that names a path climbing out
    of the folder of its `astra.yaml`, where the recipe runs, or one inside a sub-analysis's
    folder: the code a recipe runs is tracked in the folder of its `astra.yaml`, outside every
    sub-analysis's, or its output's inputs give it."""
    inner = [member.identity.folder for member in parts(context.stack, context.stack.root)]
    for member, analysis in editable:
        folder = member.identity.folder
        below = [each for each in inner if paths.lies_inside(each, folder)]
        for id_, output in analysis.outputs.items():
            named: list[str] = []
            for path in _paths(output.recipe.command):
                inside = paths.join(folder, path)  # tidied; None where it climbs out
                if inside is None or not (inside == folder or paths.lies_inside(inside, folder)):
                    named.append(f"`{path}`, outside the folder of its astra.yaml")
                elif sub := next((each for each in below if paths.lies_inside(inside, each)), None):
                    named.append(f"`{path}`, inside `{sub}`, a sub-analysis's folder")
            if not named:
                continue
            message = (
                f"the command names {'; '.join(named)}: a recipe should run only code tracked in "
                "the folder of its astra.yaml, outside every sub-analysis's folder, or that its "
                "output's inputs give it"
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
