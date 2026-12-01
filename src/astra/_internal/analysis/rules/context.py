"""What every validator rule is a function of.

A `Context` holds the Stack and what `universes.py` derives from it, each computed once, as a
`cached_property` of the Context, and the predicates that the rules consult before reporting: a
rule on an undetermined subject isn't reported anywhere.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property

from astra._internal.analysis import universes
from astra._internal.analysis.stack import Element, Identity, Pointer, Resolution, Stack
from astra._internal.analysis.universes import Identified, Selection
from astra._internal.documents.catalogue import Catalogue
from astra.model.diagnostic import Diagnostic, Location


@dataclass(frozen=True)
class Context:
    stack: Stack
    catalogue: Catalogue

    def at(self, identity: Identity, pointer: Pointer, key: str | None = None) -> Location:
        """Where `pointer`, and its key `key`, are in `identity`'s file."""
        return self.stack.location(identity, pointer, key)

    def diagnostic(
        self, code: str, message: str, location: Location, related: Iterable[Location] = ()
    ) -> Diagnostic:
        """A diagnostic for `code`, at its rule's level."""
        return self.catalogue.diagnostic(code, message, location, related)

    def named(self, universes: Iterable[Element], file: Identity) -> str:
        """Universes as a message about `file` names them: `u1` and `u2` for its analysis's own,
        and `v1` of `subanalysis` for those of the analysis in another folder."""
        by_analysis: dict[Identity, list[str]] = {}
        for universe in universes:
            by_analysis.setdefault(universe.analysis, []).append(f"`{universe.id}`")
        each = [
            _listed(ids) if analysis == file else f"{_listed(ids)} of `{analysis}`"
            for analysis, ids in by_analysis.items()
        ]
        return _listed(each)

    # --- what universes.py derives ---

    @cached_property
    def selections(self) -> Mapping[Element, Selection | None]:
        """Every universe's effective selection, None where it has none."""
        return universes.selections(self.stack, self.written)

    @cached_property
    def pins(self) -> Mapping[Resolution, Element | None]:
        """The universe each pin names."""
        return universes.pins(self.stack)

    @cached_property
    def per_universe(self) -> frozenset[Element]:
        """The outputs built per universe."""
        return universes.per_universe(self.stack)

    @cached_property
    def depends(self) -> universes.Depends:
        """What each output and switch depends on directly."""
        return universes.depends(self.stack)

    @cached_property
    def cycles(self) -> frozenset[Element]:
        """The outputs and switches that depend on themselves (`OUTPUT_CYCLE`)."""
        return universes.cycles(self.depends)

    @cached_property
    def written(self) -> Mapping[Element, tuple[Resolution, ...]]:
        """The addresses each decision, output, switch and universe writes."""
        return universes.written(self.stack)

    @cached_property
    def meaning(self) -> universes.Meaning:
        """What each switch takes, and whether each element has a result, in each universe
        (Elements *takes*, Results *has a result*)."""
        return universes.Meaning(
            self.stack, self.written, self.selections, self.pins, self.per_universe, self.cycles
        )

    @cached_property
    def results(self) -> tuple[Identified, ...]:
        """The results the specification identifies, each after every result it reads (Results
        *identity*)."""
        return universes.identified(
            self.stack, self.meaning, self.written, self.pins, self.per_universe
        )

    def has_result(self, element: Element, universe: Element | None) -> bool | None:
        """Whether `element` has a result in `universe` (Results *has a result*;
        `Meaning.has_result`)."""
        return self.meaning.has_result(element, universe)

    # --- when a rule isn't checked ---

    def names_nothing(self, resolution: Resolution) -> bool:
        """An address that doesn't resolve, that goes through a declaration whose analysis is
        undetermined, or that, without a pin, names a switch or an output with results per
        universe through a declaration with a `commit` (Rules `UNRESOLVED_ADDRESS`), names
        nothing, and no rule is checked on what it would name."""
        element = resolution.element
        if element is None:
            return True
        if resolution.pin is not None or all(d.declared.commit is None for d in resolution.chain):
            return False
        return element.kind == "switch" or element in self.per_universe

    def on_cycle(self, element: Element | None) -> bool:
        """Whether `element` is an output or a switch on a cycle, on whose results' places, and
        on what reads it, no rule but `OUTPUT_CYCLE` is checked."""
        return element in self.cycles


def _listed(items: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
