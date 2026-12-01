"""What each universe selects, what each switch takes, which outputs have results where, and
where each result goes (Elements, Results).

Pure functions of a Stack, each of which `rules.Context` computes once:

- `selections`: every universe's selections, its own and those it takes through `derived_from`;
- `written`: the addresses each output, switch and universe writes;
- `pins`: the universe each pin names;
- `per_universe`: the outputs with results per universe, every other output having one result
  (Elements *results per universe*);
- `depends` and `cycles`: what each output and switch reads directly, through `inputs` and
  `cases`, and those that read themselves (Rules `OUTPUT_CYCLE`);
- `Meaning`: the case each switch takes in each universe (Elements *takes*), whether each
  element has a result there (Results *has a result*), why one hasn't (`Cause`), and what an
  address reads through the case each switch takes (`Through`);
- `results`: the results of the analysis, each its output and, for results per universe, its
  universe (Elements *identity*); `place`, where each puts its record and its bytes (Results
  *place*, *default place*).

The analysis at the top of a repository, in the working tree or at a commit, has the universes:
they set every decision of it and of its sub-analyses, the `astra.yaml`s read in the same tree,
and name the pins of the elements read there (`Identity.top`). A universe is named by that
analysis and its id: an `Element` of kind `universe`.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from astra._internal.analysis.stack import Element, Identity, Member, Resolution, Stack
from astra._internal.documents import document


@dataclass(frozen=True)
class Selection:
    """A universe's selections: its own keys, and those it takes through `derived_from` that
    none of its own replaces."""

    universe: Element
    entries: tuple[Resolution, ...]  # the keys it selects, own and taken, each where written

    def own(self, entry: Resolution) -> bool:
        """Whether the universe sets `entry` itself, rather than takes it."""
        return entry.owner == self.universe

    def options(self, decision: Element) -> frozenset[str]:
        """The options selected for `decision`, under any of its spellings."""
        return frozenset(
            entry.option
            for entry in self.entries
            if entry.element == decision and entry.option is not None
        )


def options(stack: Stack, decision: Element) -> Mapping[str, document.Option]:
    """The options of `decision`, a decision of a file that is valid."""
    return stack.analysis(decision.analysis).decisions[decision.id].options


def names_option(stack: Stack, resolution: Resolution) -> bool:
    """Whether a selection names an option: its address resolves to a decision, and its option
    is one of that decision's."""
    decision = resolution.element
    return decision is not None and resolution.option in options(stack, decision)


def own_universes(stack: Stack, analysis: Identity) -> tuple[Element, ...]:
    """`analysis`'s universes, in its file's order: none where its file isn't a valid document."""
    member = stack.analyses.get(analysis)
    if member is None or member.analysis is None:
        return ()
    return tuple(Element(analysis, "universe", id_) for id_ in member.analysis.universes)


def parts(stack: Stack, top: Identity) -> Iterator[Member]:
    """The analysis `top`, at the top of a repository, and its sub-analyses: each `astra.yaml`
    of the stack read in the same tree, whose decisions `top`'s universes set."""
    for member in stack.analyses.values():
        if member.identity.commit == top.commit:
            yield member


# --- selections ---


def selections(
    stack: Stack, written: Mapping[Element, tuple[Resolution, ...]]
) -> Mapping[Element, Selection | None]:
    """The selections of every universe of every file of the stack, from the keys each sets
    itself (`written`); None for a universe that has none."""
    found: dict[Element, Selection | None] = {}
    for member, _ in stack.determined():
        for universe in own_universes(stack, member.identity):
            selection(stack, universe, written, found)
    return MappingProxyType(found)


def selection(
    stack: Stack,
    universe: Element,
    written: Mapping[Element, tuple[Resolution, ...]],
    found: dict[Element, Selection | None],
    deriving: tuple[Element, ...] = (),
) -> Selection | None:
    """The selections of `universe`: without `derived_from`, its own keys; with it, those of
    the universe it names, each replaced by an own key for its decision. None where its
    `derived_from` doesn't name another of its analysis's universes, or its chain loops or
    reaches a universe with none. `found` holds the selections already made, and `deriving` the
    universes waiting on this one's."""
    if universe in found:
        return found[universe]
    analysis = stack.analysis(universe.analysis)
    own = written[universe]
    named = analysis.universes[universe.id].derived_from
    result: Selection | None = None
    if named is None:
        result = Selection(universe, own)
    else:
        parent = Element(universe.analysis, "universe", named)
        if named in analysis.universes and parent not in (*deriving, universe):
            taken = selection(stack, parent, written, found, (*deriving, universe))
            if taken is not None:
                kept = (e for e in taken.entries if not any(_one_key(e, mine) for mine in own))
                result = Selection(universe, (*kept, *own))
    found[universe] = result
    return result


def _one_key(taken: Resolution, own: Resolution) -> bool:
    """Whether an own selection replaces a taken one: one key, or two spellings of one
    decision."""
    same = own.element is not None and own.element == taken.element
    return same or taken.key == own.key


# --- the addresses each element writes ---


def written(stack: Stack) -> Mapping[Element, tuple[Resolution, ...]]:
    """The addresses each output, switch and universe of the stack's valid files writes, () for
    none: an output's `inputs` and `decisions`; a switch's `decision` and cases; the keys of a
    universe's own `decisions`."""
    found: dict[Element, list[Resolution]] = {}
    for member, analysis in stack.determined():
        for id_ in analysis.outputs:
            found[Element(member.identity, "output", id_)] = []
        for id_ in analysis.switches:
            found[Element(member.identity, "switch", id_)] = []
        for universe in own_universes(stack, member.identity):
            found[universe] = []
    for resolution in stack.resolutions:
        if resolution.owner in found:
            found[resolution.owner].append(resolution)
    return MappingProxyType({element: tuple(entries) for element, entries in found.items()})


# --- pins ---


def pins(stack: Stack) -> Mapping[Resolution, Element | None]:
    """The universe each pin names: the universe with its id of the analysis at the top of the
    repository the element its address names is read from, in the working tree or at the commit
    it is read at. None where its address names nothing, that analysis is undetermined, or has
    no such universe (`UNKNOWN_PIN_UNIVERSE`)."""
    found: dict[Resolution, Element | None] = {}
    for resolution in stack.resolutions:
        if resolution.pin is None:
            continue
        named: Element | None = None
        if resolution.element is not None:
            universe = Element(resolution.element.analysis.top, "universe", resolution.pin)
            if universe in own_universes(stack, universe.analysis):
                named = universe
        found[resolution] = named
    return MappingProxyType(found)


# --- results per universe or one result ---


def per_universe(stack: Stack) -> frozenset[Element]:
    """The outputs with results per universe (Elements *results per universe*): each output that
    lists `decisions`, or has an unpinned entry of `inputs` naming a switch or an output with
    results per universe, through any declaration. Every other output has one result. An entry
    that names nothing names no output."""
    found = {
        Element(member.identity, "output", id_)
        for member, analysis in stack.determined()
        for id_, output in analysis.outputs.items()
        if output.decisions
    }
    reads = [entry for entry in stack.resolutions if entry.field == "inputs" and entry.pin is None]
    grown = True
    while grown:
        grown = False
        for entry in reads:
            element = entry.element
            if entry.owner in found or element is None:
                continue
            if element in found or element.kind == "switch":
                assert entry.owner is not None  # the output whose `inputs` holds it
                found.add(entry.owner)
                grown = True
    return frozenset(found)


Depends = Mapping[Element, tuple[tuple[Element, Resolution], ...]]
"""What each output reads through `Output.inputs`, and each switch through its `cases`: each output
or switch an entry or a case names, with the entry or the case."""


def depends(stack: Stack) -> Depends:
    """What each output and switch depends on directly (Rules `OUTPUT_CYCLE`): each output
    or switch that an entry of its `inputs`, or one of its cases, names, pinned or not, taken or
    not, through any declaration, known by its file's identity. An address that names nothing
    names no output."""
    found: dict[Element, list[tuple[Element, Resolution]]] = {}
    for entry in stack.resolutions:
        element = entry.element
        if entry.field in ("inputs", "case") and element is not None:
            if element.kind in ("output", "switch"):
                assert entry.owner is not None  # the output or switch that writes it
                found.setdefault(entry.owner, []).append((element, entry))
    return MappingProxyType({owner: tuple(entries) for owner, entries in found.items()})


def cycles(depends: Depends) -> frozenset[Element]:
    """The outputs and switches that depend on themselves, directly or through others."""
    found = set()
    for start in depends:
        seen, todo = set(), [read for read, _ in depends[start]]
        while todo:
            current = todo.pop()
            if current == start:
                found.add(start)
                break
            if current not in seen:
                seen.add(current)
                todo.extend(read for read, _ in depends.get(current, ()))
    return frozenset(found)


def read_in(
    entry: Resolution,
    universe: Element | None,
    pinned: Mapping[Resolution, Element | None],
    per_universe: frozenset[Element],
) -> Element | None:
    """The universe in which an entry of `inputs`, a case, or evidence, read from `universe` or
    once, reads what it names (Elements *pinned address*, *takes*): for a switch, or an output
    with results per universe, the one its pin names (`pins`), or else `universe`; None for an
    input or an output with one result, whose one result is read pinned or not, and for a pin
    that names nothing."""
    element = entry.element
    if element is None or (element.kind != "switch" and element not in per_universe):
        return None
    return universe if entry.pin is None else pinned[entry]


At = tuple[Element, Element | None]
"""An element and the universe it is in, None for an output with one result. For an output, it
is a result's identity (Elements *identity*)."""


@dataclass(frozen=True)
class Taken:
    """What a switch takes in a universe (Elements *takes*): the option its decision selects
    there, and the case keyed by it, None where it has none."""

    option: str
    case: Resolution | None


@dataclass(frozen=True)
class Step:
    """A switch read on the way through an address: in the universe it is read in, the option
    its decision selects there and the case it takes."""

    switch: Element
    universe: Element
    option: str
    case: Resolution


@dataclass(frozen=True)
class Through:
    """What an address reads, through the case each switch takes (Elements *takes*): an input,
    or an output, in the universe it is read in."""

    entry: Resolution  # an entry of `inputs`, a case or an `artifact`, as written
    target: Element  # of kind `input` or `output`
    universe: Element | None  # where `target` is read; None for an input or an output with one
    # result
    steps: tuple[Step, ...]  # each switch on the way, in order


@dataclass(frozen=True)
class Cause:
    """Why an element has no result in a universe: a switch on the way has no case there for
    the option its decision selects (Elements *switch*)."""

    switch: Element
    universe: Element
    option: str


class Meaning:
    """What each switch takes in each universe (Elements *takes*), and whether each element has
    a result there (Results *has a result*), each answer computed once. An input, and an output
    with one result, always do; an output with results per universe does where everything it
    reads without a pin does; a switch does where it takes a case, and what the case names has a
    result where it reads it. A pinned entry of `inputs` never takes its reader's result away
    (`PIN_NOT_IDENTIFIED` judges it). One for each `rules.Context`."""

    def __init__(
        self,
        stack: Stack,
        written: Mapping[Element, tuple[Resolution, ...]],
        selections: Mapping[Element, Selection | None],
        pinned: Mapping[Resolution, Element | None],
        per_universe: frozenset[Element],
        cycles: frozenset[Element],
    ) -> None:
        self._stack = stack
        self._written = written
        self._selections = selections
        self._pinned = pinned
        self._per_universe = per_universe
        self._cycles = cycles
        self._taken: dict[At, Taken | None] = {}
        self._has: dict[At, bool | None] = {}

    def taken(self, switch: Element, universe: Element | None) -> Taken | None:
        """What `switch` takes in `universe`. None where that is undetermined: the switch is on a
        cycle; the universe has no selections; its `decision` names nothing; its decision is
        unset there, or two of its options are selected; the option selected isn't one of its
        decision's, or is excluded; or that option has no case while a key of its `cases` names
        no option, which may be a misspelling of it."""
        key = (switch, universe)
        if key not in self._taken:
            self._taken[key] = self._take(switch, universe)
        return self._taken[key]

    def _take(self, switch: Element, universe: Element | None) -> Taken | None:
        selection = None if universe is None else self._selections.get(universe)
        if switch in self._cycles or selection is None:
            return None
        resolved = self._stack.switches[switch]
        decision = resolved.decision.element
        if decision is None:
            return None
        selected = selection.options(decision)
        if len(selected) != 1:
            return None
        (option,) = selected
        known = options(self._stack, decision)
        if option not in known or known[option].excluded is not None:
            return None
        case = resolved.cases.get(option)
        if case is None and any(key not in known for key in resolved.cases):
            return None
        return Taken(option, case)

    def has_result(self, element: Element, universe: Element | None) -> bool | None:
        """Whether `element`, an input, an output or a switch, has a result in `universe`
        (None: once). None where that is undetermined: for an element on a cycle; for an output
        with results per universe, or a switch, in a universe with no selections; for a switch
        undetermined there; and for one that reads, without a pin, what names nothing or what is
        undetermined."""
        key = (element, universe)
        if key not in self._has:
            self._has[key] = None  # what reads itself is on a cycle, and undetermined
            self._has[key] = self._judged(element, universe)
        return self._has[key]

    def _judged(self, element: Element, universe: Element | None) -> bool | None:
        if element in self._cycles:
            return None
        if element.kind == "input" or (
            element.kind == "output" and element not in self._per_universe
        ):
            return True
        if universe is None or self._selections.get(universe) is None:
            return None
        if element.kind == "switch":
            taken = self.taken(element, universe)
            if taken is None or taken.case is None:
                return None if taken is None else False
            return self._reads(taken.case, universe)
        found: bool | None = True
        for entry in self._written[element]:
            if entry.field == "inputs" and entry.pin is None:
                found = _both(found, self._reads(entry, universe))
        return found

    def _reads(self, entry: Resolution, universe: Element) -> bool | None:
        """Whether what `entry`, an entry of `inputs` or a case, names has a result where it
        reads it from `universe`."""
        element = entry.element
        if element is None or (entry.pin is not None and self._pinned[entry] is None):
            return None
        return self.has_result(element, read_in(entry, universe, self._pinned, self._per_universe))

    def cause(self, element: Element, universe: Element | None) -> Cause | None:
        """Why `element` has no result in `universe`: the first switch, on the way through what
        it reads without a pin, that has no case there for the option its decision selects. None
        where it has one, or that is undetermined."""
        if self.has_result(element, universe) is not False:
            return None
        assert universe is not None  # only what has results per universe can have none
        if element.kind == "switch":
            taken = self.taken(element, universe)
            assert taken is not None
            if taken.case is None:
                return Cause(element, universe, taken.option)
            return self._cause(taken.case, universe)
        for entry in self._written[element]:
            if entry.field == "inputs" and entry.pin is None:
                if self._reads(entry, universe) is False:
                    return self._cause(entry, universe)
        return None

    def _cause(self, entry: Resolution, universe: Element) -> Cause | None:
        assert entry.element is not None
        at = read_in(entry, universe, self._pinned, self._per_universe)
        return self.cause(entry.element, at)

    def through(self, entry: Resolution, universe: Element | None) -> Through | None:
        """What `entry`, an entry of `inputs`, a case or an `artifact`, reads from `universe`
        (None: once), through the case each switch on the way takes, in the universe each is read
        in (a pin sets it). None where anything on the way names nothing, a pin names no
        universe, or a switch is undetermined or takes nothing."""
        steps: list[Step] = []
        current, at = entry, universe
        while True:
            element = current.element
            if element is None or (current.pin is not None and self._pinned[current] is None):
                return None
            at = read_in(current, at, self._pinned, self._per_universe)
            if element.kind != "switch":
                if element in self._per_universe and at is None:
                    return None
                return Through(entry, element, at, tuple(steps))
            taken = self.taken(element, at)  # None on a cycle, so this ends
            if at is None or taken is None or taken.case is None:
                return None
            steps.append(Step(element, at, taken.option, taken.case))
            current = taken.case


def _both(one: bool | None, other: bool | None) -> bool | None:
    """Kleene's and: False over None, None over True."""
    if one is False or other is False:
        return False
    return None if one is None or other is None else True


# --- the results, and where they go ---


def results(
    stack: Stack,
    meaning: Meaning,
    written: Mapping[Element, tuple[Resolution, ...]],
    per_universe: frozenset[Element],
) -> tuple[At, ...]:
    """The results of the analysis (Elements *identity*), each its output and, for results per
    universe, its universe: for each output of the analysis and its sub-analyses, its one
    result, or one in each universe of the analysis where it has a result; then each result from
    a commit that one of them reads, or the analysis's evidence cites, directly or through
    others. An output whose result is undetermined there has none, as only in an analysis that
    isn't valid."""
    root = stack.root
    found: dict[At, None] = {}
    for member in parts(stack, root):
        if member.analysis is None:
            continue
        for id_ in member.analysis.outputs:
            output = Element(member.identity, "output", id_)
            each = own_universes(stack, root) if output in per_universe else (None,)
            for universe in each:
                if meaning.has_result(output, universe) is True:
                    found[output, universe] = None
    todo = list(found)
    for entry in stack.resolutions:  # what is cited without a pin has a result read once
        if entry.field == "artifact" and entry.file.commit == root.commit:
            through = meaning.through(entry, None)
            if through is not None and through.target.kind == "output":
                todo.append((through.target, through.universe))
    while todo:
        output, universe = todo.pop()
        found.setdefault((output, universe), None)
        for entry in written[output]:
            if entry.field == "inputs":
                through = meaning.through(entry, universe)
                if through is not None and through.target.kind == "output":
                    read = (through.target, through.universe)
                    if read not in found:
                        todo.append(read)
    return tuple(found)


@dataclass(frozen=True)
class Place:
    """Where a result is kept (Results *place*, *default place*): each path from the top of the
    tree its output's file is read in, in that file's folder."""

    address: str  # its output's id, then `#` and its universe's id for results per universe
    record: (
        str  # .astra/records/{universe}/{id}.{format}.json, or .astra/records/{id}.{format}.json
    )
    bytes: str  # results/{universe}/{id}.{format}, or results/{id}.{format}


def place(stack: Stack, result: At) -> Place:
    """Where `result` is kept: beside its output's recipe, in the folder of its file."""
    output, universe = result
    format_ = stack.analysis(output.analysis).outputs[output.id].format
    folder = output.analysis.folder
    each = () if universe is None else (universe.id,)
    name = f"{output.id}.{format_}"
    return Place(
        "#".join((output.id, *each)),
        posixpath.join(folder, ".astra", "records", *each, f"{name}.json"),
        posixpath.join(folder, "results", *each, name),
    )
