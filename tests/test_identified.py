"""The results the specification identifies (`Context.results`; Results *identity*, *has a
result*, *results from a commit*), each after what it reads, and where each is kept (`place`).

The stacks are `test_validate`'s worked example; `tests.stacks`' root, whose `subanalysis` and
`inner` have outputs nothing reads, and which reads `upstream`, a remote, in its own `v1`; a
sub-analysis whose output reads a switch with no case in one universe; a top with no universes;
and a top that reads its own top at a commit through a switch there, and cites another of its
results.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.analysis.universes import Identified, Place, place
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import by_url, head, repository
from tests.stacks import PINNING, ROOT, UPSTREAM
from tests.test_validate import WORKED_EXAMPLE

Shown = tuple[str, str, str | None]
"""A result: its output's analysis, as `Identity` shows it, its output's id, and its universe's
id, None for one result."""


def context(top: Path) -> Context:
    stack = bind(WorktreeReader(top, Repository(top)), "")[0]
    assert stack is not None
    return Context(stack, Catalogue.load())


def shown(result: Identified) -> Shown:
    universe = None if result.universe is None else result.universe.id
    return str(result.output.analysis), result.output.id, universe


def identified(top: Path) -> list[Shown]:
    """Each result identified, in order."""
    return [shown(result) for result in context(top).results]


def each_after_what_it_reads(top: Path) -> bool:
    """Whether each result comes after every result it reads, through the case each switch
    takes."""
    found = context(top)
    seen: set[Identified] = set()
    for result in found.results:
        for entry in found.written[result.output]:
            if entry.field != "inputs":
                continue
            through = found.meaning.through(entry, result.universe)
            assert through is not None
            if through.target.kind == "output":
                if Identified(through.target, through.universe) not in seen:
                    return False
        seen.add(result)
    return True


def test_the_worked_example_has_a_result_for_each_output_in_each_universe_or_once(
    tmp_path: Path,
) -> None:
    """`output1` lists a decision, so it has a result in each of the top's universes; `output2`
    reads each pinned, so it has one result, after both."""
    top = repository(tmp_path, {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"})
    assert identified(top) == [
        (".", "output1", "u1"),
        (".", "output1", "u2"),
        (".", "output2", None),
    ]


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    upstream = by_url(tmp_path_factory.mktemp("upstream"), UPSTREAM)
    files = {**PINNING, "astra.yaml": ROOT % upstream}
    return repository(tmp_path_factory.mktemp("pinning"), files)


def test_every_output_of_the_working_tree_and_what_it_reads_at_a_commit(pinning: Path) -> None:
    """Every output of the working tree, in each of the top's universes: `subanalysis`'s
    `unread` and `inner`'s `output2`, which nothing reads, too. Of `upstream`'s, at its commit,
    only what the working tree reads, `output1` and `inner`'s `output2` in its own `v1`: not
    `output1` in its `u1`, nor `unread`."""
    (up,) = {result.owner for result in context(pinning).results if result.owner.commit}
    at = str(up)
    assert set(identified(pinning)) == {
        (".", "output1", "u1"),
        (".", "output1", "u2"),
        (".", "output5", None),
        ("subanalysis", "output1", "u1"),
        ("subanalysis", "output1", "u2"),
        ("subanalysis", "unread", "u1"),
        ("subanalysis", "unread", "u2"),
        ("subanalysis/inner", "output2", "u1"),
        ("subanalysis/inner", "output2", "u2"),
        (at, "output1", "v1"),
        (str(Identity("inner", up.commit)), "output2", "v1"),
    }
    assert each_after_what_it_reads(pinning)
    owners = {shown(result): result.owner for result in context(pinning).results}
    assert owners[at, "output1", "v1"] == up
    assert owners["subanalysis", "unread", "u1"] == Identity("")
    assert owners["subanalysis", "output1", "u1"] == Identity("")


def test_a_stack_read_in_its_own_universes_and_anothers_validates(pinning: Path) -> None:
    """Every pin of `output5` names a universe where what it reads has a result, and the root's
    universes set `inner`'s decision."""
    assert api.validate(pinning).diagnostics == ()


STAGE_GAP = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  base:
    type: metric
    format: json
    recipe:
      command: python base.py '{output}'
  fit:
    type: metric
    format: json
    inputs: [gap]
    recipe:
      command: python fit.py '{inputs.gap}' '{output}'
switches:
  gap:
    decision: d
    cases: {b: base}
"""
"""A sub-analysis whose `fit` reads `gap`, which has no case for `a`."""

TOP_GAP = """\
spec_version: "0.1.0"
analyses:
  stage: {path: stage}
universes:
  u1: {decisions: {stage.d: a}}
  u2: {decisions: {stage.d: b}}
"""


def test_an_output_has_a_result_only_where_it_has_one(tmp_path: Path) -> None:
    """`stage`'s `fit` has no result in `u1`, where `gap` takes nothing, and one in `u2`, after
    `base`, the case `gap` takes there, kept in `stage`'s folder."""
    top = repository(tmp_path, {"astra.yaml": TOP_GAP, "stage/astra.yaml": STAGE_GAP})
    assert identified(top) == [("stage", "base", None), ("stage", "fit", "u2")]
    stack = context(top).stack
    fit = Identified(
        Element(Identity("stage"), "output", "fit"), Element(Identity(""), "universe", "u2")
    )
    assert place(stack, fit) == Place(
        "fit", "fit#u2", "stage/.astra/records/u2/fit.json.json", "stage/results/u2/fit.json"
    )
    base = Identified(Element(Identity("stage"), "output", "base"), None)
    assert place(stack, base) == Place(
        "base", "base", "stage/.astra/records/base.json.json", "stage/results/base.json"
    )


def test_a_top_with_no_universes_has_no_result_per_universe(tmp_path: Path) -> None:
    """`fit` reads a switch without a pin, so it has results per universe: none where the top
    has no universes."""
    text = TOP_GAP.split("universes:")[0]
    top = repository(tmp_path, {"astra.yaml": text, "stage/astra.yaml": STAGE_GAP})
    assert identified(top) == [("stage", "base", None)]


LIB = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {x: {}, y: {}}
outputs:
  a:
    type: metric
    format: json
    recipe:
      command: python a.py '{output}'
  b:
    type: metric
    format: json
    recipe:
      command: python b.py '{output}'
  picked:
    type: metric
    format: json
    inputs: [sw]
    recipe:
      command: python pick.py '{inputs.sw}' '{output}'
  cited:
    type: metric
    format: json
    recipe:
      command: python cited.py '{output}'
switches:
  sw:
    decision: d
    cases: {x: a, y: b}
universes:
  v1: {decisions: {d: x}}
findings:
  own:
    claim: b is what matters.
    evidence: [{artifact: b}]
"""
"""The top at a commit: `picked` reads `sw`, which takes `a` in `v1`; `cited` is read by
nothing; its own finding cites `b`."""

READS_LIB = """\
spec_version: "0.1.0"
analyses:
  lib: {path: ., commit: "%s"}
outputs:
  result:
    type: table
    format: csv
    inputs: [lib.picked#v1]
    recipe:
      command: python make.py {inputs} '{output}'
findings:
  insight1:
    claim: lib's cited result is cited.
    evidence: [{artifact: lib.cited}]
"""
"""The top in the working tree, which reads `lib`, its own top at a commit, in `lib`'s `v1`, and
cites `lib`'s `cited`."""


def test_results_from_a_commit_are_those_read_through_taken_cases_or_cited(
    tmp_path: Path,
) -> None:
    """`result` reads `picked` in `lib`'s `v1`, which reads `a`, the case `sw` takes there:
    each after what it reads. `cited` is identified as the working tree's evidence cites it.
    `b`, which only a case not taken leads to and only `lib`'s own evidence cites, isn't."""
    top = repository(tmp_path, {"astra.yaml": LIB})
    commit = head(top)
    repository(top, {"astra.yaml": READS_LIB % commit})
    assert api.validate(top).diagnostics == ()
    at = str(Identity("", commit))
    assert identified(top) == [
        (at, "a", None),
        (at, "picked", "v1"),
        (".", "result", None),
        (at, "cited", None),
    ]
