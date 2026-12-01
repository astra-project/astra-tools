"""The resolved analysis: an analysis with every rule of the specification already applied.

Plain data, the same for every reader: a runner reads the results, a page reads everything. Two
rules decide what is in it.

It holds what the rules give, not what they start from. Where an `astra.yaml` writes something
only for a rule to act on, the model holds the outcome and drops the instruction: each
universe's selections and no `derived_from`, the file each entry of an output's `inputs` reads
for each result, through the case each switch takes, and a rendered command and no template. It
also keeps what the files write, as addresses resolved to refs: each output's `inputs` and each
switch's cases, so a reader can follow a branch no result takes. What a file writes to be read
by people stays as written: labels, descriptions, rationales, claims, quotes.

A result gives its place, its command, and the source of each recipe input. Each source names
the file and revision to read and, for a staged file, where the command expects it. A result's
other declarations are available by reference: its output's decisions, its universe's selection,
and its output's analysis's folder.

A reference is an id, never an object, so the model writes as JSON (`to_json`): the JSON holds
every field under its name, an optional one left out where it has no value, never null.

- A `ref` names an element among all the `astra.yaml`s of the stack: its analysis's `key`, the
  collection the file writes it in, and its id, joined by dots (`outputs.fit`,
  `stage.decisions.method`). An analysis's `key` is its canonical address: the shortest chain
  of declarations that reaches it from the analysis, among equals the first in alphabetical
  order, and "" for the analysis itself.
- A result's `id` is its address, as its record gives it (`fit#baseline`), after the key of its
  output's analysis and a colon where that isn't the analysis itself (`stage:fit#baseline`).

Every path is a path from the analysis's folder, the top of its repository, with `/` between
folders and `.` for that folder itself. A file of an analysis read at a commit is no file of the
working tree: its path is in that commit's tree, from the top of the repository it is read in. A
diagnostic's `location` names its file from the top of the repository too.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from astra.model import to_json
from astra.model.diagnostic import Diagnostic


@dataclass(frozen=True)
class Commit:
    """The commit an analysis is read at."""

    id: str
    repository: str | None = None  # the URL of another repository; None for the one that holds
    # the analysis


@dataclass(frozen=True)
class Input:
    """A file an analysis reads."""

    ref: str
    path: str
    label: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Option:
    """One of a decision's options."""

    id: str
    label: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()
    excluded: str | None = None  # why it is excluded: such an option is never selected
    insights: tuple[str, ...] = ()  # the prior insights that support it, by ref


@dataclass(frozen=True)
class Decision:
    """A choice an analysis makes, between its options."""

    ref: str
    options: tuple[Option, ...]
    label: str | None = None
    rationale: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resources:
    """What a recipe asks for."""

    cpus: float | None = None
    memory: str | None = None
    time_limit: str | None = None
    disk: str | None = None
    gpus: int | None = None


@dataclass(frozen=True)
class AuthoredReference:
    """An address as a file writes it, resolved to what it names, before any switch is read."""

    entry: str  # as written, with any pin
    target: str  # the input, output or switch it names, by ref
    universe: str | None = None  # the universe its pin names, by ref


@dataclass(frozen=True)
class Switch:
    """An alias an analysis declares: in each universe, it is read as the case its decision
    selects there. Every case is here, those no result reads too."""

    ref: str
    decision: str  # by ref
    cases: Mapping[str, AuthoredReference]  # by option id


@dataclass(frozen=True)
class Output:
    """What an analysis declares it makes."""

    ref: str
    type: str
    format: str
    label: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()
    resources: Resources | None = None  # what its recipe asks for
    decisions: tuple[str, ...] = ()  # the decisions it is made with, by ref
    inputs: tuple[AuthoredReference, ...] = ()  # each entry of its `inputs`, in order


@dataclass(frozen=True)
class TextQuoteSelector:
    """A passage quoted exactly."""

    exact: str
    prefix: str | None = None
    suffix: str | None = None


@dataclass(frozen=True)
class FragmentSelector:
    """A place in a work or an output, as a fragment identifier."""

    value: str
    conforms_to: str | None = None


@dataclass(frozen=True)
class EvidenceBinding:
    """What evidence that cites an output cites in one universe, or once."""

    universe: str | None = None  # the universe, by ref: the pin's, or one of the analysis's
    # where it cites an output with results per universe without a pin; None for an output with
    # one result
    result: str | None = None  # the result it cites there, by id; None where it has none


@dataclass(frozen=True)
class Evidence:
    """What a claim rests on: a work by DOI, or an output and the results of it cited."""

    doi: str | None = None
    version: int | None = None
    cites: tuple[str, ...] | None = None  # for evidence that cites an output, the id of each
    # result it cites (Results *Evidence*): empty where it has none; None for a DOI
    quote: TextQuoteSelector | None = None
    location: FragmentSelector | None = None
    artifact: str | None = None  # the address as written in the insight's file, with any pin
    output: str | None = None  # the output it cites, by ref; None for a DOI
    bindings: tuple[EvidenceBinding, ...] | None = None  # what it cites in each universe, or
    # once; None for a DOI


@dataclass(frozen=True)
class Insight:
    """A claim backed by evidence: what an analysis builds on, or what it concludes."""

    ref: str
    kind: Literal["prior_insight", "finding"]
    claim: str
    evidence: tuple[Evidence, ...]
    label: str | None = None
    description: str | None = None
    scope: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Universe:
    """A universe of an analysis, with the option it selects for each decision of the analysis
    and of its sub-analyses."""

    ref: str
    selection: Mapping[str, str]  # a decision's ref, and the option selected
    label: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Analysis:
    """One `astra.yaml` of the stack, the analysis's, a sub-analysis's or one read at a commit,
    with what it declares."""

    key: str  # its canonical address; "" for the analysis itself
    folder: str
    commit: Commit | None = None  # the commit it is read at; None in the working tree
    label: str | None = None
    description: str | None = None
    tags: tuple[str, ...] = ()
    declares: Mapping[str, str] = field(default_factory=dict)  # each declaration's id, and the
    # key of the analysis it reaches
    inputs: tuple[Input, ...] = ()
    decisions: tuple[Decision, ...] = ()
    outputs: tuple[Output, ...] = ()
    prior_insights: tuple[Insight, ...] = ()
    findings: tuple[Insight, ...] = ()
    universes: tuple[Universe, ...] = ()
    switches: tuple[Switch, ...] = ()


@dataclass(frozen=True)
class Source:
    """What one entry of an output's `inputs` reads for a result: an input, or another result,
    through any pin and the case each switch on the way takes."""

    entry: str  # as the output's `inputs` writes it
    path: str  # from the top of the repository tree that holds the file
    input: str | None = None  # the input it reads, by ref
    result: str | None = None  # or the result it reads, by id
    commit: Commit | None = None  # the source tree; None for a working-tree file
    staged_path: str | None = None  # working-tree destination of a historical file, if supplied


@dataclass(frozen=True)
class Place:
    """Where a result is kept (Results *place*, *default place*): in the folder of its output's
    `astra.yaml`."""

    address: str  # its output's id, then `#` and its universe's id for results per universe
    record_path: str
    file_path: str  # the result's file, where the specification puts its bytes by default: a
    # stand-in may be there in their place, as `Status.bytes` says


@dataclass(frozen=True)
class Result:
    """A result: one output's, in one universe or its one result. The results are those of the
    outputs of the analysis and its sub-analyses, in each universe where they have one, and the
    results from a commit those read (Elements *identity*)."""

    id: str
    output: str  # by ref
    place: Place
    universe: str | None = None  # by ref; None for an output with one result
    inputs: tuple[Source, ...] = ()  # one for each entry of its output's `inputs`, in order
    command: str | None = None  # its recipe's command as it runs, in the folder of its output's
    # `astra.yaml`, with each path relative to that folder. None for a result that isn't built
    # from the working tree alone: a result from a commit, or one that reads a file at a
    # commit, which has no place in the working tree, unless `resolve` was given the folder a
    # runner puts such files in (`commits`)
    commit: Commit | None = None  # the commit whose tree its place is in, where its output's
    # analysis is read at one: a result from a commit, which is never built, and whose record is
    # the one at that commit. None for a result whose place is in the working tree


@dataclass(frozen=True)
class ResolvedAnalysis:
    """An analysis, a valid one, resolved."""

    spec_version: str
    head: str | None  # the commit its repository is on, as HEAD names it: None where it has no
    # commit yet. It names the commit and not the files, which are read in the working tree
    analyses: tuple[Analysis, ...]  # the analysis, then each `astra.yaml` it declares, directly
    # or not, by key
    results: tuple[Result, ...]  # each after every result it reads
    notes: tuple[Diagnostic, ...] = ()  # what an author may want to tidy, which breaks no rule
    schema_version: Literal["astra-tools.resolved-analysis.v1"] = field(
        default="astra-tools.resolved-analysis.v1", init=False
    )

    def to_json(self) -> dict[str, Any]:
        """The model as JSON (`astra.model.to_json`)."""
        value: dict[str, Any] = to_json(self)
        return value
