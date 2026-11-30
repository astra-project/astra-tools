"""What each universe selects, what each switch takes, and what is built, reached, in scope and
used in it (Elements, Results).

Pure functions of a Stack, each of which `rules.Context` computes once:

- `selections`: every universe's effective selection;
- `written`: the addresses each decision, output, switch and universe writes;
- `imports` and `pins`: the universe each import and each pin names;
- `per_universe`: the outputs built per universe, every other output but a switch being built
  once (Elements *built per universe*);
- `depends` and `cycles`: what each output and switch reads directly, through `inputs` and
  `cases`, and those that read themselves (Rules `OUTPUT_CYCLE`);
- `Meaning`: the case each switch takes in each universe (Elements *takes*), whether each element
  is built there (Results *built*), why one isn't (`Cause`), and what a reference reads through
  the case each switch takes (`Through`);
- `run`: for one repository, what it reaches from its starting points, those of every analysis
  of its tree, built or not, the universe each address it follows is read in, the pins it
  follows into other repositories' universes, the results in scope, and the decisions each
  universe uses, may use
  (where a switch is undetermined) and uses on some branch (Results *results in scope*,
  *reaches*, *uses*, *uses on some branch*);
- `place`: where a result's record and bytes are kept, in the folder of the analysis that
  declares its output (Results *place*, *default place*).

A universe is named by the root of its repository, the only analysis that has any, and its id:
an `Element` of kind `universe`, so imports of one universe, under any ids, name one Element.
What is in one repository at one revision, a working tree or a commit, is local to its
universes: it has one tree, known by its identities' commit (`Identity.top`).
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from astra._internal.analysis.stack import Element, Identity, Kind, Resolution, Stack
from astra._internal.documents import document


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
    """Whether a constraint or a selection names an option: its address resolves to a
    decision, and its option is one of that decision's."""
    decision = resolution.element
    return decision is not None and resolution.option in options(stack, decision)


def own_universes(stack: Stack, root: Identity) -> tuple[Element, ...]:
    """The universes of the repository whose root is `root`, in its file's order, without its
    imports, which select nothing; none where its root's file is undetermined."""
    entries = stack.universes(root.commit)
    return tuple(
        Element(root.top, "universe", id_)
        for id_, universe in (entries or {}).items()
        if not universe.is_import
    )


def local(element: Element, universe: Element) -> bool:
    """Whether `element` is of the repository and revision `universe` is a universe of."""
    return element.analysis.commit == universe.analysis.commit


# --- effective selections ---


def selections(
    stack: Stack, written: Mapping[Element, tuple[Resolution, ...]]
) -> Mapping[Element, Selection | None]:
    """The effective selection of every universe of every repository the stack reads in, from
    the keys each sets itself (`written`); None for a universe that has none."""
    found: dict[Element, Selection | None] = {}
    for root in stack.roots():
        for universe in own_universes(stack, root):
            effective_selection(stack, universe, written, found)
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
        if entry is not None and not entry.is_import and parent not in (*deriving, universe):
            inherited = effective_selection(stack, parent, written, found, (*deriving, universe))
            if inherited is not None:
                result = _derive(universe, own, inherited.entries)
    found[universe] = result
    return result


def _derive(
    universe: Element, own: tuple[Resolution, ...], inherited: tuple[Resolution, ...]
) -> Selection:
    """Step 2: each own selection replaces what is inherited for its decision, under whichever
    key either names it."""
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
    writes, () for none: an output's `inputs` and `decisions`; a switch's `switch` and cases
    (Elements *switch*); a decision's options' constraints; the keys of a universe's own
    `decisions`."""
    found: dict[Element, list[Resolution]] = {}
    for member, analysis in stack.determined():
        for id_ in analysis.decisions:
            found[Element(member.identity, "decision", id_)] = []
        for id_, output in analysis.outputs.items():
            kind: Kind = "switch" if output.is_switch else "output"
            found[Element(member.identity, kind, id_)] = []
        if not member.identity.folder:
            for universe in own_universes(stack, member.identity):
                found[universe] = []
    for resolution in stack.resolutions:
        if resolution.owner in found:
            found[resolution.owner].append(resolution)
    return MappingProxyType({element: tuple(entries) for element, entries in found.items()})


# --- pins and imported universes ---


def imports(stack: Stack) -> Mapping[tuple[Identity, str], Element | None]:
    """The universe each import names, by the root whose file holds it and its id: one of
    another repository's universes; None where it names nothing."""
    found: dict[tuple[Identity, str], Element | None] = {}
    for resolution in stack.resolutions:
        if resolution.field == "import":
            assert resolution.owner is not None  # the entry of `universes` that holds it
            found[resolution.file, resolution.owner.id] = resolution.element
    return MappingProxyType(found)


def pins(
    stack: Stack, imported: Mapping[tuple[Identity, str], Element | None]
) -> Mapping[Resolution, Element | None]:
    """The universe each pin names (Elements *pin*): the entry with its id of the `universes`
    at the root of the repository whose file writes it, a universe or the one an import names,
    or else the universe with its id at the root of the repository and revision that supply the
    element its reference names. None where it names none (`UNKNOWN_PIN_UNIVERSE`), or names an
    import that names nothing, or its reference names nothing, or the root of its file's
    repository is undetermined."""
    found: dict[Resolution, Element | None] = {}
    for resolution in stack.resolutions:
        if resolution.pin is None:
            continue
        root = resolution.file.top
        entries = stack.universes(root.commit)
        entry = None if entries is None else entries.get(resolution.pin)
        named: Element | None = None
        if entry is not None and entry.is_import:
            named = imported.get((root, resolution.pin))
        elif entry is not None:
            named = Element(root, "universe", resolution.pin)
        elif entries is not None and resolution.element is not None:
            producer = resolution.element.analysis.top
            target = (stack.universes(producer.commit) or {}).get(resolution.pin)
            if target is not None and not target.is_import:
                named = Element(producer, "universe", resolution.pin)
        found[resolution] = named
    return MappingProxyType(found)


# --- built per universe or built once ---


def per_universe(stack: Stack) -> frozenset[Element]:
    """The outputs built per universe (Elements *built per universe*): each output other than a
    switch that lists `decisions`, or has an unpinned entry of `inputs` naming a switch or an
    output built per universe, by any address. Every other output is built once; a
    switch is neither. An entry that names nothing names no output."""
    found = {
        Element(member.identity, "output", id_)
        for member, analysis in stack.determined()
        for id_, output in analysis.outputs.items()
        if not output.is_switch and output.decisions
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
    not, by any address, known by its analysis's identity. An address that names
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


# --- where a result is kept ---


@dataclass(frozen=True)
class Place:
    """Where a result is kept (Results *place*, *default place*): each path from the top of the
    tree the analysis that declares its output is read in."""

    address: str  # what its record names: the output's id, then `#` and the universe's own id
    # for a result built in one
    record: str  # .astra/records/{universe}/{id}.json, or .astra/records/{id}.json
    bytes: str  # the default place: results/{universe}/{id}.{format}, or results/{id}.{format}


def place(
    stack: Stack, output: Element, universe: Element | None, name: str | None = None
) -> Place:
    """The place of the result of `output` in `universe`, or once: in the folder of the analysis
    that declares the output, under the output's id. The universe in a place is always the
    universe's own id, never an import's. `name`, another name than the output's id, in
    another folder, is for a record an earlier revision kept at the root of its repository
    (`resolve`)."""
    format_ = stack.analysis(output.analysis).outputs[output.id].format
    assert format_ is not None  # a result's output isn't a switch
    within = () if universe is None else (universe.id,)
    folder = output.analysis.folder if name is None else ""
    name = name or output.id
    return Place(
        "#".join((name, *within)),
        posixpath.join(folder, ".astra", "records", *within, f"{name}.json"),
        posixpath.join(folder, "results", *within, f"{name}.{format_}"),
    )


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


@dataclass(frozen=True)
class Cause:
    """Why an element isn't built in a universe: a switch on the way has no case there for the
    option its decision selects (Elements *switch*)."""

    switch: Element
    universe: Element
    option: str


class Meaning:
    """What each switch takes in each universe (Elements *takes*), and whether each element is
    built there (Results *built*), each answer computed once. An input, and an output built
    once, always are; an output built per universe is where everything it reads without a pin
    is; a switch is where it takes a case, and what the case names is built where it reads it. A
    pinned entry of `inputs` never makes its reader not built (`PIN_NOT_BUILT` judges it). It
    never asks whose universe it is: an output is built or not in a universe of another
    repository as it is in one of its own (`NOT_BUILT_IN_UNIVERSE` judges that). One for each
    `rules.Context`."""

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
        self._built: dict[At, bool | None] = {}

    def taken(self, switch: Element, universe: Element | None) -> Taken | None:
        """What `switch` takes in `universe`. None where that is undetermined: the switch is on a
        cycle; the universe has no effective selection; its `switch` names nothing; its decision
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

    def built(self, element: Element, universe: Element | None) -> bool | None:
        """Whether `element`, an input, an output or a switch, is built in `universe` (None:
        once). None where that is undetermined: for an element on a cycle; for an output built
        per universe, or a switch, in a universe with no effective selection; for a switch
        undetermined there; and for one that reads, without a pin, what names nothing or what is
        undetermined."""
        key = (element, universe)
        if key not in self._built:
            self._built[key] = None  # what reads itself is on a cycle, and undetermined
            self._built[key] = self._judged(element, universe)
        return self._built[key]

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
        """Whether what `entry`, an entry of `inputs` or a case, names is built where it reads
        it from `universe`."""
        element = entry.element
        if element is None or (entry.pin is not None and self._pinned[entry] is None):
            return None
        return self.built(element, read_in(entry, universe, self._pinned, self._per_universe))

    def cause(self, element: Element, universe: Element | None) -> Cause | None:
        """Why `element` isn't built in `universe`: the first switch, on the way through what it
        reads without a pin, that has no case there for the option its decision selects. None
        where it is built, or that is undetermined."""
        if self.built(element, universe) is not False:
            return None
        assert universe is not None  # only what is built per universe can be not built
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
    """Kleene's and, for what is built or in scope: False over None, None over True."""
    if one is False or other is False:
        return False
    return None if one is None or other is None else True


@dataclass(frozen=True)
class PinRead:
    """A pin that a run follows into a universe of another repository than its root's (Rules
    `PIN_NOT_BUILT`): the reference, the universe it names, and the decisions of that universe's
    repository that what is reached through it uses there, an output those it lists and a
    switch the one it switches on, through what each reads without a pin and the case each
    switch takes."""

    entry: Resolution
    universe: Element
    uses: frozenset[Element]


@dataclass(frozen=True)
class Run:
    """What one repository reaches, has in scope and uses (Results *results in scope*,
    *reaches*, *uses*, *uses on some branch*)."""

    root: Identity  # the repository's root, whose universes these are
    reached: Mapping[At, None]
    """Each output and switch reached from the repository's starting points, built there or
    not, by the universe it is reached in, None for an output built once, in the order
    reached."""
    scope: Mapping[At, bool | None]
    """Each output reached whose result is in scope, in the order reached: True, or None where
    that is undetermined."""
    reads: tuple[tuple[Resolution, Element | None], ...]
    """Each address the reach follows, with the universe it is read in: each entry of a reached
    output's `decisions`, and a reached switch's `switch`, in its universe; and each entry of a
    reached output's `inputs`, the case each reached switch takes, and each `artifact` of the
    repository's evidence, that names an output or a switch, in the universe it reads it in
    (`read_in`), None for an output built once. A pin that names no universe reads nothing."""
    pins: tuple[PinRead, ...]
    """Each pin the reach follows into a universe of another repository, in the order
    followed."""
    used: Mapping[Element, frozenset[Element]]
    """For each universe something is reached in, the decisions of its repository that it uses:
    those that results in scope there list, and those that switches reached there switch on
    (Results *uses*)."""
    maybe: Mapping[Element, frozenset[Element]]
    """For each universe, the decisions whose use there is undetermined, as it turns on a switch
    that is undetermined there, and that it doesn't otherwise use."""
    branches: Mapping[Element, frozenset[Element]]
    """For each of the root's universes, the decisions it uses on some branch, before a key's
    inheritors are counted (Results *uses on some branch*): those listed, or switched on, by what
    the root reaches there with every case of every switch followed."""
    blind: frozenset[Identity]
    """The roots whose universes' keys `UNUSED_DECISION` doesn't judge, since that reach met an
    address, or a pin, that names nothing."""


def run(
    stack: Stack,
    meaning: Meaning,
    written: Mapping[Element, tuple[Resolution, ...]],
    selections: Mapping[Element, Selection | None],
    pinned: Mapping[Resolution, Element | None],
    per_universe: frozenset[Element],
    cycles: frozenset[Element],
    root: Identity,
) -> Run:
    """What the repository whose root is `root` reaches, has in scope and uses (Results *results
    in scope*, *reaches*, *uses*), from what `meaning` says is taken and built, the addresses
    each element writes (`written`), the effective selections, the universe each pin names
    (`pins`), the outputs built per universe and the outputs and switches on a cycle.

    Its starting points are, of every analysis of its tree, the outputs other than switches
    that no case written there names, the switches that no entry of `inputs` and no case
    written there names, and what its evidence cites: an output built once, and evidence citing
    one, once; other pinned evidence in the universe its pin names; any other in each of its
    universes. From an output
    reached, every entry of its `inputs` that names an output or a switch reaches it, in the
    universe it reads it in (`read_in`), whether either is built there or not; from a switch,
    only the case it takes. Nothing is followed from an element on a cycle, nor in a universe
    with no effective selection. Reach never consults what is built.

    A starting point's result is in scope where it is built, and so is what a result in scope
    reads: each one's status, where it is reached through others, is the best of each reader's
    and its own (`_both`), True over None. Not built (False), it isn't in scope."""
    own = own_universes(stack, root)
    reached: dict[At, None] = {}
    reads: dict[tuple[Resolution, Element | None], None] = {}
    edges: dict[At, list[tuple[At, Resolution]]] = {}
    pinning: dict[tuple[Resolution, Element], None] = {}
    undetermined: list[At] = []
    roots: list[At] = []
    todo: list[At] = []

    def reach(element: Element, universe: Element | None) -> At:
        if (element, universe) not in reached:
            reached[element, universe] = None
            todo.append((element, universe))
        return element, universe

    def follow(entry: Resolution, universe: Element | None) -> At | None:
        """What an entry of `inputs`, a case or evidence reads: None for an input or nothing."""
        element = entry.element
        if element is None or element.kind == "input":
            return None
        if entry.field == "case" and entry.pin is not None and pinned[entry] is None:
            return None  # the switch is undetermined
        at = read_in(entry, universe, pinned, per_universe)
        if (element.kind == "switch" or element in per_universe) and at is None:
            return None  # a pin that names no universe
        reads[entry, at] = None
        if entry.pin is not None and at is not None and at.analysis != root:
            pinning[entry, at] = None
        return reach(element, at)

    for element in _roots(stack, root):
        for universe in own if _each(element, per_universe) else [None]:
            roots.append(reach(element, universe))
    starts = list(roots)  # all but what evidence cites, which `_branches` follows
    for entry in _cited(stack, root):
        for universe in own if entry.pin is None and _each(entry.element, per_universe) else [None]:
            cited = follow(entry, universe)
            if cited is not None:
                roots.append(cited)
    while todo:
        element, universe = todo.pop(0)
        if element in cycles:
            undetermined.append((element, universe))
            continue
        if universe is not None and selections.get(universe) is None:
            continue
        if element.kind == "switch":
            reads[stack.switches[element].decision, universe] = None
            taken = meaning.taken(element, universe)
            if taken is None:
                undetermined.append((element, universe))
            elif taken.case is not None:
                read = follow(taken.case, universe)
                if read is not None:
                    edges.setdefault((element, universe), []).append((read, taken.case))
            continue
        for entry in written[element]:
            if entry.field == "decisions":
                reads[entry, universe] = None
            elif entry.field == "inputs":
                read = follow(entry, universe)
                if read is not None:
                    edges.setdefault((element, universe), []).append((read, entry))

    status: dict[At, bool | None] = {}
    improved: list[At] = []

    def plan(key: At, found: bool | None) -> None:
        if found is False or (key in status and (status[key] is True or found is None)):
            return
        status[key] = found
        improved.append(key)

    for start in roots:
        plan(start, meaning.built(*start))
    while improved:
        key = improved.pop(0)
        for read, _ in edges.get(key, ()):
            plan(read, _both(status[key], meaning.built(*read)))
    scope = {key: status[key] for key in reached if key in status and key[0].kind == "output"}

    # A universe uses decisions of its own repository: another's, used there, breaks
    # NOT_BUILT_IN_UNIVERSE.
    used: dict[Element, set[Element]] = {}
    maybe: dict[Element, set[Element]] = {}

    def count(into: dict[Element, set[Element]], universe: Element, found: set[Element]) -> None:
        into.setdefault(universe, set()).update(d for d in found if local(d, universe))

    for (element, universe), found in scope.items():
        if universe is not None:
            count(used if found is True else maybe, universe, _listed(written, element))
    for element, universe in reached:
        if element.kind == "switch" and universe is not None and element not in cycles:
            count(used, universe, _switched_on(stack, element))
    for point in undetermined:
        beyond, _ = _branches(stack, written, pinned, per_universe, [point])
        for universe, decisions in beyond.items():
            if universe is not None:
                count(maybe, universe, decisions)

    pins_read = tuple(
        PinRead(
            entry,
            universe,
            frozenset(
                decision
                for decision in _through_pin(stack, written, edges, (entry.element, universe))
                if local(decision, universe)
            ),
        )
        for entry, universe in pinning
        if entry.element is not None
    )
    static, blind = _branches(
        stack, written, pinned, per_universe, starts, root, _cited(stack, root), own
    )
    return Run(
        root,
        MappingProxyType(reached),
        MappingProxyType(scope),
        tuple(reads),
        pins_read,
        _frozen(used),
        _frozen({u: found - used.get(u, set()) for u, found in maybe.items()}),
        MappingProxyType({u: frozenset(static.get(u, ())) for u in own}),
        frozenset(blind),
    )


def _each(element: Element | None, per_universe: frozenset[Element]) -> bool:
    """Whether a starting point, or what evidence cites without a pin, is reached in each of
    the root's universes, rather than once: a switch, or an output built per universe."""
    return element is not None and (element.kind == "switch" or element in per_universe)


def _roots(stack: Stack, root: Identity) -> list[Element]:
    """The starting points of the repository whose root is `root`, but for what its evidence
    cites (Results *results in scope*): of every analysis of its tree, the outputs other than
    switches that no case written in that tree names, and the switches that no entry of
    `inputs` and no case written there names."""
    named: set[Element] = set()
    read: set[Element] = set()
    for entry in stack.resolutions:
        if entry.file.commit == root.commit and entry.element is not None:
            if entry.field == "case":
                named.add(entry.element)
            elif entry.field == "inputs":
                read.add(entry.element)
    found: list[Element] = []
    for member, analysis in stack.determined():
        if member.identity.commit != root.commit:
            continue
        for id_, output in analysis.outputs.items():
            kind: Kind = "switch" if output.is_switch else "output"
            element = Element(member.identity, kind, id_)
            if element not in named and (kind == "output" or element not in read):
                found.append(element)
    return found


def _cited(stack: Stack, root: Identity) -> list[Resolution]:
    """The `artifact`s of the evidence of every analysis of `root`'s tree, in the files'
    order."""
    return [
        entry
        for entry in stack.resolutions
        if entry.field == "artifact" and entry.file.commit == root.commit
    ]


def _listed(written: Mapping[Element, tuple[Resolution, ...]], output: Element) -> set[Element]:
    """The decisions an output lists, that its `decisions` name."""
    return {
        entry.element
        for entry in written[output]
        if entry.field == "decisions" and entry.element is not None
    }


def _switched_on(stack: Stack, switch: Element) -> set[Element]:
    """The decision a switch switches on, if its `switch` names one."""
    decision = stack.switches[switch].decision.element
    return set() if decision is None else {decision}


def _frozen(found: Mapping[Element, set[Element]]) -> Mapping[Element, frozenset[Element]]:
    return MappingProxyType({key: frozenset(value) for key, value in found.items()})


def _through_pin(
    stack: Stack,
    written: Mapping[Element, tuple[Resolution, ...]],
    edges: Mapping[At, list[tuple[At, Resolution]]],
    start: At,
) -> frozenset[Element]:
    """The decisions that what a run reaches from `start`, through what each reads without a pin
    and the case each switch takes, uses: an output those it lists, a switch the one it switches
    on (Rules `PIN_NOT_BUILT`)."""
    found: set[Element] = set()
    seen: set[At] = set()
    todo = [start]
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        element = key[0]
        found |= _switched_on(stack, element) if element.kind == "switch" else set()
        found |= _listed(written, element) if element.kind == "output" else set()
        todo.extend(read for read, entry in edges.get(key, ()) if entry.pin is None)
    return frozenset(found)


def _branches(
    stack: Stack,
    written: Mapping[Element, tuple[Resolution, ...]],
    pinned: Mapping[Resolution, Element | None],
    per_universe: frozenset[Element],
    starts: list[At],
    root: Identity | None = None,
    cited: list[Resolution] | None = None,
    own: tuple[Element, ...] = (),
) -> tuple[dict[Element | None, set[Element]], set[Identity]]:
    """What is reached from `starts`, and from `cited` evidence, with every case of every switch
    followed, a case on an excluded option or keyed by no option too, whatever is taken or
    built, and through cycles (Results *uses on some branch*): for each universe, the decisions
    listed or switched on by what is reached there, a pinned read counting for its pin's
    universe. And, given `root`, the root whose reach this is, the roots whose keys
    `UNUSED_DECISION` can't judge: `root` where this meets an address that names nothing, and,
    where a pin names no universe, the root of the repository holding it and of the one whose
    element it names."""
    found: dict[Element | None, set[Element]] = {}
    blind: set[Identity] = set()
    seen: set[At] = set()
    todo: list[At] = []

    def nothing() -> None:
        if root is not None:
            blind.add(root)

    def follow(entry: Resolution, universe: Element | None) -> None:
        element = entry.element
        if element is None:
            nothing()
            return
        if entry.pin is not None and pinned[entry] is None:
            if root is not None:
                blind.update((root, entry.file.top, element.analysis.top))
            return
        if element.kind == "input":
            return
        at = read_in(entry, universe, pinned, per_universe)
        if (element.kind == "switch" or element in per_universe) and at is None:
            return
        todo.append((element, at))

    todo.extend(starts)
    for entry in cited or ():
        unpinned = entry.pin is None and _each(entry.element, per_universe)
        for universe in own if unpinned else [None]:
            follow(entry, universe)
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        element, universe = key
        if element.kind == "switch":
            resolved = stack.switches[element]
            if resolved.decision.element is None:
                nothing()
            found.setdefault(universe, set()).update(_switched_on(stack, element))
            for case in resolved.cases.values():
                follow(case, universe)
            continue
        for entry in written[element]:
            if entry.field == "decisions":
                if entry.element is None:
                    nothing()
                else:
                    found.setdefault(universe, set()).add(entry.element)
            elif entry.field == "inputs":
                follow(entry, universe)
    return found, blind
