"""requirements() and unread(): which results of a resolved analysis a request requires, and the
request a runner makes by default.

Both read only the model: each result's `inputs`, which already follow the case each switch
takes and each pin; each switch's cases, those not taken too; and each universe's selection.
So another implementation, over the same JSON, gives the same answer.

A request asks for results by id, and for switches in a universe (`switches.s#u1`), which ask
for what the switch takes there. Its universes, U, are those of the results and switches it
asks for. Then each result is:

- required: asked for, taken by a switch asked for, or read by a required result, through any
  pin, transitively;
- not required, of the rest: a result per universe in a universe outside U, and a result that
  is off-branch. That is one a case a switch doesn't take, in a universe of U, leads to, and
  nothing on the branch does;
- optional: every other result.

A case leads to its target, in its pin's universe where it has one, and to what that reads.
On the branch is what a root reaches without passing through a case not taken: a root is a
result, or a switch in a universe, that nothing reads or names, in a universe of U, or a result
of an output with one result that nothing reads or names. A result names what it reads; an
output's entry names a switch, pinned in its pin's universe, and otherwise in each universe the
output has a result in; and a case names its target, taken or not. Evidence names nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from astra.model.requirements import Requirements
from astra.model.resolved_analysis import ResolvedAnalysis


def requirements(analysis: ResolvedAnalysis, asked: Iterable[str]) -> Requirements:
    """Each result of `analysis` as the request `asked` requires it. Raises ValueError, naming
    each, for an item that is neither a result's id nor a switch's ref and a universe where it
    takes a case."""
    graph = _Graph(analysis)
    found: list[str] = []
    universes: set[str] = set()  # U
    unknown = []
    for item in dict.fromkeys(asked):
        ref, _, id_ = item.rpartition("#")
        where = [universe for universe in graph.where.get(ref, ()) if _id(universe) == id_]
        if item in graph.results:
            found.append(item)
            universe = graph.results[item].universe
        elif where and graph.identified(ref, where[0]):
            found += filter(None, (graph.result(ref, where[0]),))
            universe = where[0]
        else:
            unknown.append(item)
            continue
        if universe is not None:
            universes.add(universe)
    if unknown:
        listed = ", ".join(f"`{item}`" for item in unknown)
        raise ValueError(
            f"{listed} name{'s' if len(unknown) == 1 else ''} nothing: give a result's id, or a "
            "switch's ref and a universe where it takes a case"
        )
    required = graph.closure(found)
    results, switches = graph.named()
    roots = [
        result.id
        for result in analysis.results
        if result.id not in results and (result.universe is None or result.universe in universes)
    ]
    roots += filter(
        None,
        (
            graph.result(ref, universe)
            for ref, where in graph.where.items()
            for universe in where
            if universe in universes and (ref, universe) not in switches
        ),
    )
    branch = graph.closure(roots)
    led = graph.closure(target for universe in universes for target in graph.untaken(universe))
    outside = {
        result.id
        for result in analysis.results
        if result.universe is not None and result.universe not in universes
    }
    not_required = (outside | led - branch) - required
    ids = [result.id for result in analysis.results]
    return Requirements(
        tuple(id_ for id_ in ids if id_ in required),
        tuple(id_ for id_ in ids if id_ not in required and id_ not in not_required),
        tuple(id_ for id_ in ids if id_ in not_required),
    )


def unread(analysis: ResolvedAnalysis) -> tuple[str, ...]:
    """The request a runner makes by default: each result of the working tree that nothing reads
    or names, each result that evidence of the working tree cites, in the results' order; then
    each switch in a universe of the top that nothing reads or names, where it takes a case."""
    graph = _Graph(analysis)
    results, switches = graph.named()
    cited = {
        id_
        for each in analysis.analyses
        if each.commit is None
        for insight in (*each.prior_insights, *each.findings)
        for evidence in insight.evidence
        for id_ in evidence.cites or ()
    }
    top = [universe.ref for universe in analysis.analyses[0].universes]
    return (
        *(
            result.id
            for result in analysis.results
            if result.id in cited or (result.commit is None and result.id not in results)
        ),
        *(
            f"{ref}#{_id(universe)}"
            for ref, where in graph.where.items()
            for universe in top
            if universe in where
            and (ref, universe) not in switches
            and graph.identified(ref, universe)
        ),
    )


def _id(universe: str) -> str:
    """A universe's id, from its ref."""
    return universe.rpartition(".")[2]


class _Graph:
    """What both functions read of the model, by id and ref."""

    def __init__(self, analysis: ResolvedAnalysis) -> None:
        self.analysis = analysis
        self.results = {result.id: result for result in analysis.results}
        self.ids = {(result.output, result.universe): result.id for result in analysis.results}
        self.inputs = {input_.ref for each in analysis.analyses for input_ in each.inputs}
        self.switches = {
            switch.ref: switch for each in analysis.analyses for switch in each.switches or ()
        }
        self.selections = {
            universe.ref: universe.selection
            for each in analysis.analyses
            for universe in each.universes
        }
        # Each switch's universes: those that select an option for its decision.
        self.where = {
            ref: tuple(
                universe
                for universe, selection in self.selections.items()
                if switch.decision in selection
            )
            for ref, switch in self.switches.items()
        }

    def end(self, target: str, universe: str | None) -> tuple[str, str | None] | None:
        """Where `target`, named in `universe`, leads: to itself, an input or an output; or, for
        a switch, where the case it takes there leads, in the case's pin's universe where it has
        one. None where a switch on the way takes no case."""
        while target in self.switches:
            switch = self.switches[target]
            selection = self.selections.get(universe or "", {})
            case = switch.cases.get(selection.get(switch.decision, ""))
            if case is None:
                return None
            target, universe = case.target, case.universe or universe
        return target, universe

    def result(self, target: str, universe: str | None) -> str | None:
        """The result `target`, named in `universe`, leads to: its output's result there, or
        that output's one result; None for an input, and where it leads to no result."""
        end = self.end(target, universe)
        return None if end is None else self.ids.get(end) or self.ids.get((end[0], None))

    def identified(self, switch: str, universe: str) -> bool:
        """Whether `switch` takes a case in `universe` that leads to an input or a result."""
        end = self.end(switch, universe)
        if end is None:
            return False
        return end[0] in self.inputs or self.result(switch, universe) is not None

    def named(self) -> tuple[set[str], set[tuple[str, str]]]:
        """The results, and the switches in a universe, by ref and universe ref, that something
        reads or names: a result's read, an output's entry and a case, taken or not."""
        results = {
            source.result
            for result in self.analysis.results
            for source in result.inputs
            if source.result is not None
        }
        switches: set[tuple[str, str]] = set()
        has_results: dict[str, list[str]] = {}  # each output's universes, where it has a result
        for result in self.analysis.results:
            if result.universe is not None:
                has_results.setdefault(result.output, []).append(result.universe)
        for each in self.analysis.analyses:
            for output in each.outputs:
                for entry in output.inputs or ():
                    if entry.target in self.switches:
                        pinned = () if entry.universe is None else (entry.universe,)
                        switches.update(
                            (entry.target, universe)
                            for universe in pinned or has_results.get(output.ref, ())
                        )
        for ref, switch in self.switches.items():
            for universe in self.where[ref]:
                for case in switch.cases.values():
                    there = case.universe or universe
                    if case.target in self.switches:
                        switches.add((case.target, there))
                    else:
                        results.update(filter(None, (self.result(case.target, there),)))
        return results, switches

    def untaken(self, universe: str) -> Iterator[str]:
        """Each result a case that a switch doesn't take in `universe` leads to."""
        selection = self.selections[universe]
        for switch in self.switches.values():
            if switch.decision in selection:
                for option, case in switch.cases.items():
                    if option != selection[switch.decision]:
                        found = self.result(case.target, case.universe or universe)
                        if found is not None:
                            yield found

    def closure(self, ids: Iterable[str]) -> set[str]:
        """`ids`, and every result they read, transitively."""
        found: set[str] = set()
        todo = list(ids)
        while todo:
            id_ = todo.pop()
            if id_ not in found:
                found.add(id_)
                todo += (s.result for s in self.results[id_].inputs if s.result is not None)
        return found
