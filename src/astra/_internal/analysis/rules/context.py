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
from astra._internal.analysis.universes import At, Run, Selection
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
        """Universes as a message about `file` names them: `u1` and `u2` for its repository's
        own, and `v1` of the repository at a commit, or of the working tree, for another's."""
        by_root: dict[Identity, list[str]] = {}
        for universe in universes:
            by_root.setdefault(universe.analysis, []).append(f"`{universe.id}`")
        each = [
            _listed(ids) if root == file.top else f"{_listed(ids)} of {_tree(root)}"
            for root, ids in by_root.items()
        ]
        return _listed(each)

    def spelled(self, element: Element) -> str:
        """An element's address from the root of its repository, such as `stage.decision2`."""
        return ".".join(filter(None, (self.stack.address(element.analysis), element.id)))

    # --- what universes.py derives ---

    @cached_property
    def selections(self) -> Mapping[Element, Selection | None]:
        """Every universe's effective selection, None where it has none."""
        return universes.selections(self.stack, self.written)

    @cached_property
    def imports(self) -> Mapping[tuple[Identity, str], Element | None]:
        """The universe each import names, by its file's analysis and its id."""
        return universes.imports(self.stack)

    @cached_property
    def pins(self) -> Mapping[Resolution, Element | None]:
        """The universe each pin names."""
        return universes.pins(self.stack, self.imports)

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
        """What each switch takes, and whether each element is built, in each universe (Elements
        *takes*, Results *built*)."""
        return universes.Meaning(
            self.stack, self.written, self.selections, self.pins, self.per_universe, self.cycles
        )

    @cached_property
    def runs(self) -> Mapping[Identity, Run]:
        """For the root of each repository the stack reads in, what it reaches, has in scope and
        uses (Results *uses*): a repository's universes are judged from its own root, at its
        revision."""
        return MappingProxyType(
            {
                root: universes.run(
                    self.stack,
                    self.meaning,
                    self.written,
                    self.selections,
                    self.pins,
                    self.per_universe,
                    self.cycles,
                    root,
                )
                for root in self.stack.roots()
            }
        )

    @cached_property
    def run(self) -> Run | None:
        """The run of the stack's root; None where its file is undetermined."""
        return self.runs.get(self.stack.root)

    @cached_property
    def scope(self) -> tuple[At, ...]:
        """The results in scope, each as its output and its universe, None for one built once,
        in the order reached (Results *results in scope*)."""
        run = self.run
        return () if run is None else tuple(at for at, found in run.scope.items() if found)

    def used(self, universe: Element) -> frozenset[Element]:
        """The decisions `universe` uses, judged from its own repository's root (Results
        *uses*)."""
        run = self.runs.get(universe.analysis)
        return frozenset() if run is None else run.used.get(universe, frozenset())

    def maybe(self, universe: Element) -> frozenset[Element]:
        """The decisions whose use in `universe`, judged from its own repository's root, is
        undetermined."""
        run = self.runs.get(universe.analysis)
        return frozenset() if run is None else run.maybe.get(universe, frozenset())

    def built(self, element: Element, universe: Element | None) -> bool | None:
        """Whether `element` is built in `universe` (Results *built*; `Meaning.built`)."""
        return self.meaning.built(element, universe)

    # --- when a rule isn't checked ---

    def no_universe(self, resolution: Resolution) -> bool:
        """Whether `resolution` is written in an entry of a sub-analysis's `universes`, which is
        no universe: it breaks `UNIVERSES_IN_SUB_ANALYSIS`, and no other rule is checked on what
        it writes."""
        owner = resolution.owner
        return owner is not None and owner.kind == "universe" and bool(owner.analysis.folder)

    def names_nothing(self, resolution: Resolution) -> bool:
        """An address that doesn't resolve, or that goes through an analysis that is
        undetermined, names nothing, and no rule is checked on what it would name."""
        return resolution.element is None

    def on_cycle(self, element: Element | None) -> bool:
        """Whether `element` is an output or a switch on a cycle, on whose results, and on what
        reads it, no rule but `OUTPUT_CYCLE` is checked."""
        return element in self.cycles


def _tree(root: Identity) -> str:
    """The repository whose root is `root`, at its revision, as a message names it."""
    if root.commit is None:
        return "the working tree"
    return f"the repository read at `{root.commit}`"


def _listed(items: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
