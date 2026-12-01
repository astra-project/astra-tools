"""The results of an analysis (Elements *identity*): each output of the analysis and of its
sub-analyses, once or in each universe where it has a result, then each result from a commit
that one of them reads, or the analysis's evidence cites; and where each is kept, beside its
output's recipe (Results *place*).

The stacks are `test_validate`'s worked example; an `output5` reading `subanalysis`, a
sub-analysis, in the analysis's `u1`, and `upstream`, a remote, in its own `u1` and `v1`, where
`inner` is `upstream`'s sub-analysis; and a switch that takes no case in a universe.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.analysis.universes import At, place
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import by_url, repository
from tests.test_validate import WORKED_EXAMPLE

SUBANALYSIS = """\
spec_version: "0.1.0"
analyses:
  inner: {path: inner}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: python src/output1.py '{inputs.input1}' '{decisions.decision1}' '{output}'
  unread:
    type: metric
    format: json
    decisions: [decision1, inner.decision2]
    recipe:
      command: >-
        python src/unread.py '{decisions.decision1}' '{decisions.inner.decision2}' '{output}'
"""
"""`subanalysis`, which declares `inner`, in its folder, and an output nothing reads, made with
`inner`'s decision."""

INNER = """\
spec_version: "0.1.0"
inputs:
  input2: {path: data/input2.csv}
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  output2:
    type: metric
    format: json
    inputs: [input2]
    decisions: [decision2]
    recipe:
      command: python src/output2.py '{inputs.input2}' '{decisions.decision2}' '{output}'
"""
"""`subanalysis`'s `inner`, a sub-analysis, with no universes."""

UPSTREAM = {
    "astra.yaml": SUBANALYSIS
    + """\
universes:
  u1:
    decisions: {decision1: a, inner.decision2: b}
  v1:
    decisions: {decision1: b, inner.decision2: a}
""",
    "data/input1.csv": "2\n",
    "inner/astra.yaml": INNER,
    "inner/data/input2.csv": "3\n",
}
"""The files of `upstream`, a repository of its own: `SUBANALYSIS` at its top, whose universes
set its decisions and its `inner`'s."""

ROOT = """\
spec_version: "0.1.0"
analyses:
  subanalysis: {path: subanalysis}
  upstream: %s
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, subanalysis.output1]
    decisions: [decision1]
    recipe:
      command: >-
        python src/output1.py '{inputs.input1}' '{inputs.subanalysis.output1}'
        '{decisions.decision1}' '{output}'
  output5:
    type: table
    format: csv
    inputs:
      - subanalysis.output1#u1         # the analysis's u1
      - upstream.output1#u1            # upstream's own u1
      - upstream.output1#v1            # upstream's own v1
      - upstream.inner.output2#v1      # inner's output2, in upstream's v1
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions:
      decision1: a
      subanalysis.decision1: a
      subanalysis.inner.decision2: a
  u2:
    decisions:
      decision1: b
      subanalysis.decision1: b
      subanalysis.inner.decision2: b
findings:
  insight1:
    claim: The decision of subanalysis changes its output.
    evidence: [{artifact: subanalysis.output1}]
"""
"""The analysis, with `output5`, and a finding citing `subanalysis.output1` without a pin; `%s`
is `upstream`'s declaration (`by_url`). Its universes set every decision of it and of its
sub-analyses, `subanalysis` and `subanalysis`'s `inner`."""

PINNING = {
    "data/input1.csv": "1\n",
    "subanalysis/astra.yaml": SUBANALYSIS,
    "subanalysis/data/input1.csv": "2\n",
    "subanalysis/inner/astra.yaml": INNER,
    "subanalysis/inner/data/input2.csv": "3\n",
}
"""The files of the stack whose analysis is `ROOT`, but its own."""

ROOT_ID, SUB_ID = Identity(""), Identity("subanalysis")


def context(top: Path) -> Context:
    stack = bind(WorktreeReader(top, Repository(top)))[0]
    assert stack is not None
    return Context(stack, Catalogue.load())


def named(found: tuple[At, ...]) -> list[tuple[str, str]]:
    """Each result: the folder of its output's `astra.yaml`, at its commit where it has one, and
    its address."""
    return [(str(output.analysis), place_of(output, universe)) for output, universe in found]


def place_of(output: Element, universe: Element | None) -> str:
    return output.id if universe is None else f"{output.id}#{universe.id}"


def from_commit(found: tuple[At, ...]) -> Identity:
    """The analysis read at a commit, at the top of its repository, whose results are read."""
    (top,) = {output.analysis.top for output, _ in found if output.analysis.commit is not None}
    return top


@pytest.fixture(scope="module")
def worked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"}
    return repository(tmp_path_factory.mktemp("worked"), files)


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    upstream = by_url(tmp_path_factory.mktemp("upstream"), UPSTREAM)
    files = {**PINNING, "astra.yaml": ROOT % upstream}
    return repository(tmp_path_factory.mktemp("pinning"), files)


def test_the_worked_example_has_its_three_results(worked: Path) -> None:
    """`output1`'s results in `u1` and in `u2`, and `output2`'s one result; the finding citing
    `output2` adds none."""
    found = context(worked).results
    assert [(output.id, universe and universe.id) for output, universe in found] == [
        ("output1", "u1"),
        ("output1", "u2"),
        ("output2", None),
    ]


def test_every_output_of_the_analysis_and_its_sub_analyses_has_its_results(pinning: Path) -> None:
    """Each output of the analysis, of `subanalysis` and of its `inner` has a result in each of
    the analysis's universes, or its one result: `unread`, which nothing reads, too. The
    results from a commit are only those something reads: `upstream`'s `output1` in its own `u1`
    and `v1`, and its `inner`'s `output2` in `v1`, but not `inner`'s `output2` in `u1`, nor
    `upstream`'s `unread`."""
    found = context(pinning).results
    up = from_commit(found)
    up_inner = Identity("inner", up.commit)
    assert set(named(found)) == {
        (".", "output1#u1"),
        (".", "output1#u2"),
        (".", "output5"),
        ("subanalysis", "output1#u1"),
        ("subanalysis", "output1#u2"),
        ("subanalysis", "unread#u1"),
        ("subanalysis", "unread#u2"),
        ("subanalysis/inner", "output2#u1"),
        ("subanalysis/inner", "output2#u2"),
        (str(up), "output1#u1"),
        (str(up), "output1#v1"),
        (str(up_inner), "output2#v1"),
    }
    assert len(found) == len(set(found))


def test_a_pin_names_a_universe_of_the_top_of_its_elements_repository(pinning: Path) -> None:
    """`upstream.output1#u1` names `upstream`'s own `u1`, not the analysis's, as `output1` is
    read from `upstream`'s repository; `subanalysis.output1#u1` names the analysis's `u1`, the
    top of its own repository's; and `upstream.inner.output2#v1` the `v1` of `upstream`, at the
    top of the repository `inner` is read in."""
    found = context(pinning)
    up = from_commit(found.results)
    pins = {entry.written: universe for entry, universe in found.pins.items()}
    assert pins == {
        "subanalysis.output1#u1": Element(ROOT_ID, "universe", "u1"),
        "upstream.output1#u1": Element(up, "universe", "u1"),
        "upstream.output1#v1": Element(up, "universe", "v1"),
        "upstream.inner.output2#v1": Element(up, "universe", "v1"),
    }


def test_each_result_is_kept_beside_its_outputs_recipe(pinning: Path) -> None:
    """A result's record and bytes are in the folder of its output's `astra.yaml`, under its
    universe's id for results per universe, its file's name its output's id and format, and its
    record's that name with `.json`; its address is its output's id and its pin. Every route to
    it leads there: `subanalysis`'s `output1` in `u1`, which `output1` reads without a pin and
    `output5` pinned, has one place."""
    found = context(pinning)
    stack = found.stack
    output1 = Element(SUB_ID, "output", "output1")
    reads = [
        entry for entry in stack.resolutions if entry.field == "inputs" and entry.element == output1
    ]
    assert [entry.written for entry in reads] == ["subanalysis.output1", "subanalysis.output1#u1"]
    kept = place(stack, (output1, Element(ROOT_ID, "universe", "u1")))
    assert (kept.address, kept.record, kept.bytes) == (
        "output1#u1",
        "subanalysis/.astra/records/u1/output1.json.json",
        "subanalysis/results/u1/output1.json",
    )
    once = place(stack, (Element(ROOT_ID, "output", "output5"), None))
    assert (once.address, once.record, once.bytes) == (
        "output5",
        ".astra/records/output5.csv.json",
        "results/output5.csv",
    )


def test_a_stack_read_in_its_own_universes_and_a_remotes_validates(pinning: Path) -> None:
    assert api.validate(pinning).diagnostics == ()


GAP = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
switches:
  chosen:
    decision: decision1
    cases: {a: input1}
outputs:
  uses:
    type: metric
    format: json
    inputs: [chosen]
    recipe:
      command: python make.py '{inputs.chosen}' '{output}'
universes:
  u1: {decisions: {decision1: a}}
  u2: {decisions: {decision1: b}}
"""
"""`uses` reads the switch `chosen`, which has no case for `b`."""


def test_an_output_has_no_result_where_a_switch_it_reads_takes_no_case(tmp_path: Path) -> None:
    """`uses` has results per universe, as it reads a switch without a pin, and a result in
    `u1`, where `chosen` takes `input1`, but none in `u2`, where it takes no case."""
    top = repository(tmp_path, {"astra.yaml": GAP, "data/input1.csv": "1\n"})
    assert named(context(top).results) == [(".", "uses#u1")]


NO_UNIVERSES = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  never:
    type: figure
    format: png
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
  once:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
"""
"""An analysis with no universes: `never` has results per universe, `once` one result."""


def test_an_output_with_results_per_universe_has_none_without_universes(tmp_path: Path) -> None:
    top = repository(tmp_path, {"astra.yaml": NO_UNIVERSES})
    assert named(context(top).results) == [(".", "once")]
