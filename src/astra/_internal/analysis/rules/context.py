"""What every validator rule is a function of.

A `Context` holds the Stack and what `universes.py` derives from it, each computed once, as a
`cached_property` of the Context, and the predicates that the rules consult before reporting: a
rule on an undetermined subject isn't reported anywhere.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType

from astra._internal.analysis import universes
from astra._internal.analysis.stack import Element, Identity, Pointer, Resolution, Stack
from astra._internal.analysis.universes import At, Selection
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

    def named(self, elements: Iterable[Element], file: Identity) -> str:
        """Universes, or outputs, as a message about `file` names them: `u1` and `u2` for those of
        its own, a universe being its top analysis's, and `v1` of `upstream` for others."""
        by_analysis: dict[Identity | None, list[str]] = {}
        for element in elements:
            own = element.analysis == (file.top if element.kind == "universe" else file)
            by_analysis.setdefault(None if own else element.analysis, []).append(f"`{element.id}`")
        each = [
            _listed(ids) if analysis is None else f"{_listed(ids)} of {self.spelled(analysis)}"
            for analysis, ids in by_analysis.items()
        ]
        return _listed(each)

    def spelled(self, analysis: Identity) -> str:
        """An `astra.yaml` as a message names it: by its canonical address, or as the analysis."""
        key = self.keys.get(analysis)
        return "the analysis" if key == "" else f"`{analysis if key is None else key}`"

    @cached_property
    def keys(self) -> Mapping[Identity, str]:
        """Each `astra.yaml` of the stack that a declaration reaches, by its canonical address:
        the shortest chain of declarations that reaches it from the analysis, among equals the
        first in alphabetical order, its ids joined by dots; "" for the analysis itself."""
        chains: dict[Identity, tuple[str, ...]] = {self.stack.root: ()}
        reached = [self.stack.root]
        while reached:
            found: dict[Identity, tuple[str, ...]] = {}
            for owner in reached:
                for id_, declaration in self.stack.analyses[owner].declarations.items():
                    target, chain = declaration.reached, (*chains[owner], id_)
                    if target is None or target in chains:
                        continue
                    if target not in found or chain < found[target]:
                        found[target] = chain
            chains |= found
            reached = list(found)
        return MappingProxyType({identity: ".".join(chain) for identity, chain in chains.items()})

    # --- what universes.py derives ---

    @cached_property
    def selections(self) -> Mapping[Element, Selection | None]:
        """Every universe's selections, None where it has none."""
        return universes.selections(self.stack, self.written)

    @cached_property
    def pins(self) -> Mapping[Resolution, Element | None]:
        """The universe each pin names."""
        return universes.pins(self.stack)

    @cached_property
    def per_universe(self) -> frozenset[Element]:
        """The outputs with results per universe."""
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
        """The addresses each output, switch and universe writes."""
        return universes.written(self.stack)

    @cached_property
    def meaning(self) -> universes.Meaning:
        """What each switch takes, and whether each element has a result, in each universe
        (Elements *takes*, Results *has a result*)."""
        return universes.Meaning(
            self.stack, self.written, self.selections, self.pins, self.per_universe, self.cycles
        )

    @cached_property
    def results(self) -> tuple[At, ...]:
        """The results of the analysis, and the results from a commit they read
        (`universes.results`)."""
        return universes.results(self.stack, self.meaning, self.written, self.per_universe)

    def has_result(self, element: Element, universe: Element | None) -> bool | None:
        """Whether `element` has a result in `universe` (Results *has a result*)."""
        return self.meaning.has_result(element, universe)

    # --- when a rule isn't checked ---

    def names_nothing(self, resolution: Resolution) -> bool:
        """An address that doesn't resolve, or that goes through a declaration whose analysis is
        undetermined, names nothing, and no rule is checked on what it would name."""
        return resolution.element is None

    def on_cycle(self, element: Element | None) -> bool:
        """Whether `element` is an output or a switch on a cycle, on whose results' places, and
        on what reads it, no rule but `OUTPUT_CYCLE` is checked."""
        return element in self.cycles


def _listed(items: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
