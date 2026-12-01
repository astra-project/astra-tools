"""What each universe selects, what each switch takes and what has a result (Elements,
Results).

Pure functions of a Stack, each of which `rules.Context` computes once:

- `selections`: every universe's effective selection;
- `written`: the addresses each decision, output, switch and universe writes;
- `pins`: the universe each pin names;
- `per_universe`: the outputs built per universe, every other output but a switch being built
  once (Elements *built per universe*);
- `depends` and `cycles`: what each output and switch reads directly, through `inputs` and
  `cases`, and those that read themselves (Rules `OUTPUT_CYCLE`);
- `Meaning`: the case each switch takes in each universe (Elements *takes*), whether each element
  has a result there (Results *has a result*), why one hasn't
  (`Cause`), and what a reference reads through the case each switch takes (`Through`);
- `identified`: the results the specification identifies, each after what it reads (Results
  *identity*); `place`, where one is kept, beside its recipe (Results *place*, *default place*).

A universe is named by its analysis and its id: an `Element` of kind `universe`.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from astra._internal.analysis.stack import Declaration, Element, Identity, Resolution, Stack
from astra._internal.documents import document

Chain = tuple[Declaration, ...]
"""Declarations from one analysis's file, each in the file of the analysis the one before reaches:
an address's, or a key's, as far as they resolve."""


@dataclass(frozen=True)
class Selection:
    """A universe's effective selection."""

    universe: Element
    entries: tuple[Resolution, ...]  # the keys it selects, own and inherited, each where written

    def own(self, entry: Resolution) -> bool:
        """Whether the universe sets `entry` itself, rather than inherits it."""
        return entry.owner == self.universe

    def options(self, decision: Element) -> frozenset[str]:
        """The options selected for `decision`, under any of its spellings."""
        return frozenset(
            entry.option
            for entry in self.entries
            if entry.element == decision and entry.option is not None
        )


def options(stack: Stack, decision: Element) -> Mapping[str, document.Option]:
    """The options of `decision`, a decision of an analysis whose file is valid."""
    return stack.analysis(decision.analysis).decisions[decision.id].options


def names_option(stack: Stack, resolution: Resolution) -> bool:
    """Whether a selection names an option: its address resolves to a decision, and its option
    is one of that decision's."""
    decision = resolution.element
    return decision is not None and resolution.option in options(stack, decision)


def own_universes(stack: Stack, analysis: Identity) -> tuple[Element, ...]:
    """`analysis`'s universes, in its file's order."""
    return tuple(Element(analysis, "universe", id_) for id_ in stack.analysis(analysis).universes)


# --- effective selections ---


def selections(
    stack: Stack, written: Mapping[Element, tuple[Resolution, ...]]
) -> Mapping[Element, Selection | None]:
    """The effective selection of every universe of every analysis of the stack, from the keys
    each sets itself (`written`); None for a universe that has none."""
    found: dict[Element, Selection | None] = {}
    for member, analysis in stack.determined():
        for id_ in analysis.universes:
            element = Element(member.identity, "universe", id_)
            effective_selection(stack, element, written, found)
    return MappingProxyType(found)


def effective_selection(
    stack: Stack,
    universe: Element,
    written: Mapping[Element, tuple[Resolution, ...]],
    found: dict[Element, Selection | None],
    deriving: tuple[Element, ...] = (),
) -> Selection | None:
    """The effective selection of `universe`: without `derived_from`, its own keys (step 1);
    with it, those it inherits, each replaced by an own key for its decision (step 2). None
    where its `derived_from` doesn't name another of its analysis's universes, or its chain
    loops or reaches a universe with no effective selection. `found` holds the selections
    already made, and `deriving` the universes waiting on this one's."""
    if universe in found:
        return found[universe]
    analysis = stack.analysis(universe.analysis)
    own = written[universe]
    named = analysis.universes[universe.id].derived_from
    result: Selection | None = None
    if named is None:  # step 1
        result = Selection(universe, own)
    else:
        parent = Element(universe.analysis, "universe", named)
        entry = analysis.universes.get(named)
        if entry is not None and parent not in (*deriving, universe):
            inherited = effective_selection(stack, parent, written, found, (*deriving, universe))
            if inherited is not None:
                result = _derive(universe, own, inherited.entries)
    found[universe] = result
    return result


def _derive(
    universe: Element, own: tuple[Resolution, ...], inherited: tuple[Resolution, ...]
) -> Selection:
    """Step 2: each own selection replaces what is inherited for its decision."""
    kept = tuple(entry for entry in inherited if not any(_one_key(entry, mine) for mine in own))
    return Selection(universe, (*kept, *own))


def _one_key(inherited: Resolution, own: Resolution) -> bool:
    """Whether an own selection replaces an inherited one: one key, or two spellings of one
    decision."""
    same = own.element is not None and own.element == inherited.element
    return same or inherited.key == own.key


# --- the addresses each element writes ---


def written(stack: Stack) -> Mapping[Element, tuple[Resolution, ...]]:
    """The addresses each decision, output, switch and universe of the stack's valid files
    writes, () for none: an output's `inputs` and `decisions`; a switch's `decision` and cases
    (Elements *switch*); the keys of a universe's own `decisions`."""
    found: dict[Element, list[Resolution]] = {}
    for member, analysis in stack.determined():
        for id_ in analysis.decisions:
            found[Element(member.identity, "decision", id_)] = []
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
    repository its element is read from, in the working tree or at the commit it is read at.
    None where that analysis has none (`UNKNOWN_PIN_UNIVERSE`), or its reference names nothing."""
    found: dict[Resolution, Element | None] = {}
    for resolution in stack.resolutions:
        if resolution.pin is None:
            continue
        named: Element | None = None
        if resolution.element is not None:
            top = resolution.element.analysis.top
            member = stack.analyses.get(top)  # not in a stack bound below the top
            if member is not None and member.analysis is not None:
                if resolution.pin in member.analysis.universes:
                    named = Element(top, "universe", resolution.pin)
        found[resolution] = named
    return MappingProxyType(found)


# --- built per universe or built once ---


def per_universe(stack: Stack) -> frozenset[Element]:
    """The outputs built per universe (Elements *built per universe*): each output other than a
    switch that lists `decisions`, or has an unpinned entry of `inputs` naming a switch or an
    output built per universe, through any declaration. Every other output is built once; a
    switch is neither. An entry that names nothing names no output."""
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
    not, through any declaration, known by its analysis's identity. An address that names
    nothing names no output."""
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


@dataclass(frozen=True)
class Place:
    """Where a result is kept (Results *place*): each path from the top of the tree it is read
    in."""

    name: str  # its output's id
    address: str  # the name, then `#` and the universe's own id for results per universe
    record: str  # the place of its record
    bytes: str  # the default place of its bytes


def read_in(
    entry: Resolution,
    universe: Element | None,
    pinned: Mapping[Resolution, Element | None],
    per_universe: frozenset[Element],
) -> Element | None:
    """The universe in which an entry of `inputs`, a case, or evidence, read from `universe` or
    once, reads what it names (Elements *pin*, *takes*): for a switch, or an output built per
    universe, the one its pin names (`pins`), or else `universe`; None for an input or an output
    built once, whose one result is read pinned or not, and for a pin that names nothing."""
    element = entry.element
    if element is None or (element.kind != "switch" and element not in per_universe):
        return None
    return universe if entry.pin is None else pinned[entry]


At = tuple[Element, Element | None]
"""An element and the universe it is in, None for an output built once."""


@dataclass(frozen=True)
class Taken:
    """What a switch takes in a universe (Elements *takes*): the option its decision selects
    there, and the case keyed by it, None where it has none."""

    option: str
    case: Resolution | None


@dataclass(frozen=True)
class Step:
    """A switch read on the way through a reference: in the universe it is read in, the option
    its decision selects there and the case it takes."""

    switch: Element
    universe: Element
    option: str
    case: Resolution


@dataclass(frozen=True)
class Through:
    """What a reference reads, through the case each switch takes (Elements *takes*): an input,
    or an output other than a switch, in the universe it is read in."""

    entry: Resolution  # an entry of `inputs`, a case or an `artifact`, as written
    target: Element  # of kind `input` or `output`
    universe: Element | None  # where `target` is read; None for an input or an output built once
    steps: tuple[Step, ...]  # each switch on the way, in order

    @property
    def chain(self) -> Chain:
        """The declarations from the entry's file to the target's analysis: the entry's, then
        each case's."""
        return (*self.entry.chain, *(d for step in self.steps for d in step.case.chain))


@dataclass(frozen=True)
class Cause:
    """Why an element has no result in a universe: a switch on the way has no case there for the
    option its decision selects (Elements *switch*)."""

    switch: Element
    universe: Element
    option: str


class Meaning:
    """What each switch takes in each universe (Elements *takes*), and whether each element has
    a result there (Results *has a result*), each answer computed once. An input, and an output
    built once, always have one; an output built per universe has one where everything it reads
    without a pin has one; a switch has one where it takes a case that is pinned, or that names
    what has one where it reads it. A pin never takes its reader's result away:
    `PIN_NOT_IDENTIFIED` judges it where it is written. One for each `rules.Context`."""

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
        self._results: dict[At, bool | None] = {}

    def taken(self, switch: Element, universe: Element | None) -> Taken | None:
        """What `switch` takes in `universe`. None where that is undetermined: the switch is on a
        cycle; the universe has no effective selection; its `decision` names nothing; its decision
        is unset there, or two of its options are selected; the option selected isn't one of its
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
        """Whether `element`, an input, an output or a switch, has a result in `universe` (None:
        once). None where that is undetermined: for an element on a cycle; for an output built
        per universe, or a switch, in a universe with no effective selection; for a switch
        undetermined there, or whose case taken there is pinned to no universe; and for one that
        reads, without a pin, what names nothing or what is undetermined."""
        key = (element, universe)
        if key not in self._results:
            self._results[key] = None  # what reads itself is on a cycle, and undetermined
            self._results[key] = self._judged(element, universe)
        return self._results[key]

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
            if taken.case.pin is not None:  # it counts: `PIN_NOT_IDENTIFIED` judges its pin
                return None if self._pinned[taken.case] is None else True
            return self._reads(taken.case, universe)
        found: bool | None = True
        for entry in self._written[element]:
            if entry.field == "inputs" and entry.pin is None:
                found = _both(found, self._reads(entry, universe))
        return found

    def _reads(self, entry: Resolution, universe: Element) -> bool | None:
        """Whether what `entry`, an entry of `inputs` or a case without a pin, names has a
        result where it reads it from `universe`."""
        element = entry.element
        if element is None:
            return None
        return self.has_result(element, read_in(entry, universe, self._pinned, self._per_universe))

    def cause(self, element: Element, universe: Element | None) -> Cause | None:
        """Why `element` has no result in `universe`: the first switch, on the way through what
        it reads without a pin, that has no case there for the option its decision selects. None
        where it has one, or that is undetermined."""
        if self.has_result(element, universe) is not False:
            return None
        assert universe is not None  # only what is built per universe can have none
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
    """Kleene's and, for what has a result: False over None, None over True."""
    if one is False or other is False:
        return False
    return None if one is None or other is None else True


# --- the results the specification identifies ---


@dataclass(frozen=True)
class Identified:
    """A result the specification identifies (Results *identity*): its output's, in a universe
    of the top of the tree its output is read in, or, for an output with one result, once."""

    output: Element
    universe: Element | None  # None for an output with one result

    @property
    def owner(self) -> Identity:
        """The analysis it belongs to: its universe's, a top, or, for one result, its
        output's."""
        return self.output.analysis if self.universe is None else self.universe.analysis


def identified(
    stack: Stack,
    meaning: Meaning,
    written: Mapping[Element, tuple[Resolution, ...]],
    pinned: Mapping[Resolution, Element | None],
    per_universe: frozenset[Element],
) -> tuple[Identified, ...]:
    """The results the specification identifies, each after every result it reads (Results
    *results per universe*, *has a result*, *results from a commit*): each output of the
    working tree, in each of the top's universes where it has a result, or once; and the results
    from a commit that those read, and that the working tree's evidence cites, each with what it
    reads in turn. A result reads, through a switch, only the case it takes there."""
    tops = own_universes(stack, stack.root.top)
    found: dict[Identified, None] = {}

    def add(output: Element, universe: Element | None) -> None:
        result = Identified(output, universe)
        if result in found or meaning.has_result(output, universe) is not True:
            return  # found already, or no result there: none on a cycle
        for entry in written[output]:
            if entry.field == "inputs":
                through = meaning.through(entry, universe)
                if through is not None and through.target.kind == "output":
                    add(through.target, through.universe)
        found[result] = None

    tree = stack.root.commit  # the working tree's
    working = [member for member, _ in stack.determined() if member.identity.commit == tree]
    for member in working:
        for id_ in stack.analysis(member.identity).outputs:
            output = Element(member.identity, "output", id_)
            for universe in tops if output in per_universe else [None]:
                add(output, universe)
    for entry in stack.resolutions:
        if entry.field != "artifact" or entry.file.commit != tree:
            continue
        unpinned = entry.pin is None and entry.element in per_universe
        for universe in tops if unpinned else [pinned.get(entry)]:
            through = meaning.through(entry, universe)
            if through is not None:
                add(through.target, through.universe)
    return tuple(found)


def place(stack: Stack, result: Identified) -> Place:
    """`result`'s place (Results *address*, *place*, *default place*), in the folder of its
    output's analysis: its address, the output's id, pinned at its universe for results per
    universe; the place of its record, `.astra/records/{universe}/{id}.{format}.json`; and the
    default place of its bytes, `results/{universe}/{id}.{format}`. For one result, neither has
    `{universe}/`."""
    output = result.output
    format_ = stack.analysis(output.analysis).outputs[output.id].format
    universe = () if result.universe is None else (result.universe.id,)
    folder = output.analysis.folder
    return Place(
        output.id,
        "#".join((output.id, *universe)),
        posixpath.join(folder, ".astra", "records", *universe, f"{output.id}.{format_}.json"),
        posixpath.join(folder, "results", *universe, f"{output.id}.{format_}"),
    )
