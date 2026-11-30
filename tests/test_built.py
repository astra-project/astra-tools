"""The rule on the universe a thing is read in, `NOT_BUILT_IN_UNIVERSE`: an output built per
universe, a switch or a decision is used only in a universe of its own repository and revision;
with what isn't checked where a name names nothing or a universe has no effective selection.

In the keeping stack, everything is the working tree's: the root reads `subanalysis` and
`stage.inner`, folders it reaches by their names, in its own universes, and `subanalysis` uses
the root's `decision1` through `parent: {path: ..}`. The breaking stack declares `previous`, the
repository at an earlier commit: its files use what is `previous`'s in the root's universes,
and what is the working tree's in `previous`'s, which the root imports. A submodule, with a
universe `v1` of its own, is read the same way. The last stack reads the analysis's own earlier
result, in a universe both revisions have.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import git, head, repository

SUBANALYSIS = """\
spec_version: "0.1.0"
analyses:
  parent: {path: ..}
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
    decisions: [decision1, parent.decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{decisions.parent.decision1}' '{output}'
"""
"""`subanalysis`, which uses its parent's `decision1`."""

INNER = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  out:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
  chosen:
    switch: d
    cases: {a: out, b: out}
"""
"""`inner`: an output built per universe, and a switch on its own decision."""

STAGE = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  stage_out:
    type: metric
    format: json
    inputs: [inner.out]
    decisions: [d]
    recipe:
      command: python make.py '{output}'
"""
"""`stage`, which reads `inner`, the folder below it."""

ROOT = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output6:
    type: metric
    format: json
    inputs:
      - subanalysis.output1
      - subanalysis.output1#u1
      - stage.inner.out
      - stage.inner.chosen
      - stage.stage_out
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a, subanalysis.decision1: a, stage.d: a, stage.inner.d: a}
  u2:
    decisions: {decision1: b, subanalysis.decision1: b, stage.d: b, stage.inner.d: b}
"""
"""Reads what the working tree holds, in the root's own universes."""

FILES = {
    "astra.yaml": ROOT,
    "subanalysis/astra.yaml": SUBANALYSIS,
    "subanalysis/data/input1.csv": "1\n",
    "stage/astra.yaml": STAGE,
    "stage/inner/astra.yaml": INNER,
}

LIBRARY = ROOT + "  v1:\n    derived_from: u1\n"
"""The root of a repository of its own, with a universe `v1`."""

BROKEN_STAGE = (
    STAGE
    + """\
  misread:
    type: metric
    format: json
    inputs:
      - stage_out#previous_u1      # the working tree's, in previous's u1
      - inner.chosen#previous_u1   # the working tree's switch, in previous's u1
    recipe:
      command: python make.py '{output}'
"""
)
"""`stage`, pinning its own output, and `inner`'s switch, to `previous`'s `u1`, by the root's
import `previous_u1`."""


def broken_root(commit: str) -> str:
    """A root that declares `previous`, the repository at `commit`, and uses what is
    `previous`'s in its own universes, in each place a use can be written. `output8` reads
    through `nothere`, which names nothing, and `u4` has no effective selection."""
    return (
        ROOT.replace(
            "decisions:\n  decision1:\n",
            f"analyses:\n  previous: {{path: ., commit: '{commit}'}}\ndecisions:\n  decision1:\n",
            1,
        ).replace(
            "universes:\n",
            """\
  output7:
    type: metric
    format: json
    inputs:
      - previous.stage.inner.out          # previous's, in the root's universes
      - previous.stage.inner.out#u1       # previous's, pinned to the root's u1
      - previous.stage.inner.chosen       # previous's switch
      - previous.stage.inner.out#previous_u1
      - stage.misread
    decisions: [previous.decision1]
    recipe:
      command: python make.py '{output}'
  gate:
    switch: previous.stage.d
    cases: {a: output6, b: output6}
  output8:
    type: metric
    format: json
    inputs: [nothere.output1]
    recipe:
      command: python make.py '{output}'
universes:
""",
        )
        + """\
  u4:
    derived_from: u9
  previous_u1: {analysis: previous, universe: u1}
"""
    )


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    return api.validate(repository(tmp_path_factory.mktemp("kept"), FILES))


@pytest.fixture(scope="module")
def broken(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    top = repository(tmp_path_factory.mktemp("broken"), FILES)
    files = {"astra.yaml": broken_root(head(top)), "stage/astra.yaml": BROKEN_STAGE}
    return api.validate(repository(top, files))


def found(report: api.ValidationReport, code: str) -> list[tuple[str, str]]:
    return [(d.location.file, d.location.pointer) for d in report.diagnostics if d.code == code]


def message(report: api.ValidationReport, file: str, pointer: str) -> str:
    (diagnostic,) = [
        d
        for d in report.diagnostics
        if d.code == "NOT_BUILT_IN_UNIVERSE"
        and (d.location.file, d.location.pointer) == (file, pointer)
    ]
    return diagnostic.message


def test_what_the_working_tree_holds_is_read_in_the_roots_universes(
    kept: api.ValidationReport,
) -> None:
    """The root's universes select the decisions of `subanalysis`, `stage` and `stage.inner`, so
    its `output6` reads their outputs built per universe, and a switch, without a pin, or pinned
    to `u1`; and `subanalysis` uses the root's `decision1` as `parent.decision1`: all are of one
    repository and revision, whichever folder declares them."""
    assert kept.diagnostics == ()


def test_each_use_of_another_revisions_element_in_a_universe_here_breaks_it(
    broken: api.ValidationReport,
) -> None:
    """`previous` is the repository at a commit, which builds its results in its own universes:
    in the root's file, its output read without a pin or pinned to the root's `u1`, its switch
    read, its decision listed, and its decision switched on, each break NOT_BUILT_IN_UNIVERSE,
    an error, at the address; pinned to `previous`'s own `u1`, through the import, the output is
    read where it is built."""
    here = [
        ("astra.yaml", "/outputs/output7/inputs/0"),
        ("astra.yaml", "/outputs/output7/inputs/1"),
        ("astra.yaml", "/outputs/output7/inputs/2"),
        ("astra.yaml", "/outputs/output7/decisions/0"),
        ("astra.yaml", "/outputs/gate/switch"),
    ]
    assert [at for at in found(broken, "NOT_BUILT_IN_UNIVERSE") if at[0] == "astra.yaml"] == here
    assert ("astra.yaml", "/outputs/output7/inputs/3") not in found(broken, "NOT_BUILT_IN_UNIVERSE")
    assert all(d.level == "error" for d in broken.diagnostics if d.code == "NOT_BUILT_IN_UNIVERSE")
    unpinned = message(broken, "astra.yaml", "/outputs/output7/inputs/0")
    assert unpinned.startswith("`previous.stage.inner.out` reads an output in `u1` and `u2`, ")
    assert "read through `previous`, declared with a `commit`" in unpinned
    assert unpinned.endswith("Pin one of them")
    pinned = message(broken, "astra.yaml", "/outputs/output7/inputs/1")
    assert pinned.startswith("`previous.stage.inner.out#u1` pins an output to `u1`, ")
    listed = message(broken, "astra.yaml", "/outputs/output7/decisions/0")
    assert listed.startswith("`previous.decision1` lists a decision in `u1` and `u2`, ")
    assert listed.endswith("Use a decision of this repository instead")
    switched = message(broken, "astra.yaml", "/outputs/gate/switch")
    assert switched.startswith("`previous.stage.d` switches on a decision in `u1` and `u2`, ")


def test_what_the_working_tree_holds_pinned_to_another_revisions_universe_breaks_it(
    broken: api.ValidationReport,
) -> None:
    """Case 146: in `stage`'s file, `stage_out#previous_u1` pins `stage`'s own output, and
    `inner.chosen#previous_u1` the working tree's switch, to `previous`'s `u1`, through the
    root's import: each is reported where it is written, naming the universe as another
    repository's. What `stage_out` and `chosen` read and use in turn there, of the working tree
    too, is reported no more."""
    in_stage = [at for at in found(broken, "NOT_BUILT_IN_UNIVERSE") if at[0] != "astra.yaml"]
    assert in_stage == [
        ("stage/astra.yaml", "/outputs/misread/inputs/0"),
        ("stage/astra.yaml", "/outputs/misread/inputs/1"),
    ]
    own = message(broken, "stage/astra.yaml", "/outputs/misread/inputs/0")
    assert own.startswith(
        "`stage_out#previous_u1` pins an output to `u1` of the repository read at `"
    )
    assert "a universe of another repository than its own" in own
    switch = message(broken, "stage/astra.yaml", "/outputs/misread/inputs/1")
    assert switch.startswith("`inner.chosen#previous_u1` pins a switch to `u1` of the repository")
    assert not [d for d in broken.diagnostics if d.location.file == "stage/inner/astra.yaml"], (
        "nothing is reported in the file of what is misread"
    )


def test_nothing_follows_for_the_universes_from_what_is_another_revisions(
    broken: api.ValidationReport,
) -> None:
    """A universe uses only decisions of its own repository and revision, so the root's
    universes miss none of `previous`'s that `output7` and `gate` bring in, and `previous`'s own
    miss none of the working tree's: NOT_BUILT_IN_UNIVERSE is the one rule broken, beside the
    address and the `derived_from` that name nothing."""
    assert {d.code for d in broken.diagnostics} == {
        "NOT_BUILT_IN_UNIVERSE",
        "UNRESOLVED_ADDRESS",
        "UNKNOWN_DERIVED_FROM",
    }


def test_nothing_is_checked_where_it_is_undetermined(
    broken: api.ValidationReport,
) -> None:
    """The rule isn't checked in `u4`, which has no effective selection, nor through `nothere`,
    which names nothing."""
    ours = [d for d in broken.diagnostics if d.code == "NOT_BUILT_IN_UNIVERSE"]
    assert not [d for d in ours if "`u4`" in d.message]
    assert not [d for d in ours if d.location.pointer.startswith("/outputs/output8/inputs/")]
    assert [
        d.code for d in broken.diagnostics if d.location.pointer == "/outputs/output8/inputs/0"
    ] == ["UNRESOLVED_ADDRESS"]


def test_a_submodules_output_is_built_in_its_own_universes(tmp_path: Path) -> None:
    """A submodule is another repository, read at the commit its gitlink records: its output
    built per universe, reached by the folder's name, is read pinned to one of its own
    universes, which a pin with no entry at the root falls to, and never in the root's."""
    library = repository(tmp_path / "library", {**FILES, "astra.yaml": LIBRARY})
    top = repository(tmp_path / "root", {"astra.yaml": 'spec_version: "0.1.0"\n'})
    git(top, "submodule", "add", "--quiet", library.as_uri(), "lib")
    root = """\
spec_version: "0.1.0"
outputs:
  result:
    type: metric
    format: json
    inputs: [lib.stage.inner.out#v1, lib.stage.inner.out]
    recipe:
      command: python make.py '{output}'
universes:
  u1: {}
"""
    report = api.validate(repository(top, {"astra.yaml": root}))
    assert [(d.code, d.location.pointer) for d in report.diagnostics] == [
        ("NOT_BUILT_IN_UNIVERSE", "/outputs/result/inputs/1")
    ]
    assert "a submodule, read at the commit its gitlink records" in report.diagnostics[0].message


PREVIOUS = """\
spec_version: "0.1.0"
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
universes:
  u1:
    decisions: {decision1: a}
"""
"""The analysis as it was at an earlier commit, with a `u1` of its own."""

COMPARED = """\
  compared:
    type: table
    format: csv
    inputs:
      - output1#u1
      - previous.output1#u1           # NOT_BUILT_IN_UNIVERSE
      - previous.output1#previous_u1
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a}
  previous_u1:                 # previous's own u1, imported
    analysis: previous
    universe: u1
"""


def test_an_earlier_commits_result_is_read_through_an_import(tmp_path: Path) -> None:
    """Where `previous` names the analysis's own folder at a commit and both have a `u1`,
    `previous.output1#u1` names the root's own `u1`, which builds nothing of `previous`, so it
    breaks `NOT_BUILT_IN_UNIVERSE`; with the import, `previous.output1#previous_u1` reads
    `output1` in `previous`'s own `u1`, a result in scope."""
    top = repository(tmp_path, {"astra.yaml": PREVIOUS, "data/input1.csv": "1\n"})
    commit = git(top, "rev-parse", "HEAD").strip()
    declared = f"analyses:\n  previous:\n    path: .\n    commit: {commit}\ninputs:\n"
    later = PREVIOUS.replace("inputs:\n", declared, 1).split("universes:\n")[0] + COMPARED
    repository(top, {"astra.yaml": later})
    report = api.validate(top)
    pinned = [(d.code, d.location.pointer) for d in report.diagnostics]
    assert pinned == [("NOT_BUILT_IN_UNIVERSE", "/outputs/compared/inputs/1")]
    stack = bind(WorktreeReader(top, Repository(top)), "")[0]
    assert stack is not None
    scope = Context(stack, Catalogue.load()).scope
    here, there = Identity(""), Identity("", commit)
    assert (Element(here, "output", "output1"), Element(here, "universe", "u1")) in scope
    assert (Element(here, "output", "compared"), None) in scope
    assert (Element(there, "output", "output1"), Element(there, "universe", "u1")) in scope
