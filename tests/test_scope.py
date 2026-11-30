"""The results in scope (Results *results in scope*), which start at every analysis of the
repository, and the repositories whose universes they are built in, each judged from its own
root.

The stacks are `test_validate`'s worked example; an `output5` reading `subanalysis` in the
root's `u1`, and `upstream`, a remote, in its own `u1` and `v1`, where `v1` selects the
decision of `inner`, a folder of `upstream`'s; `stage.lib.output1#v1`, read through a folder
and its alias for a remote; one output read by its folders' names and through an alias; and
outputs nothing reads, in a sub-analysis nothing names.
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
from tests.conftest import by_url, repository
from tests.test_validate import WORKED_EXAMPLE

SUBANALYSIS = """\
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
  unread:
    type: metric
    format: json
    decisions: [decision1, inner.decision2]
    recipe:
      command: >-
        python src/unread.py '{decisions.decision1}' '{decisions.inner.decision2}' '{output}'
"""
"""`subanalysis`, with `inner` in a folder below it, and an output nothing reads, made with
`inner`'s decision: it is in scope like any other, so the universes of its repository use that
decision, whether `subanalysis` is the root or a folder below it."""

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
"""`subanalysis`'s `inner`, with no universes of its own."""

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
"""The files of `upstream`, a repository of its own: `subanalysis` at its top, whose own
universes select `inner`'s decision."""

ROOT = """\
spec_version: "0.1.0"
analyses:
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
      - subanalysis.output1#u1               # the root's u1
      - upstream.output1#upstream_u1         # upstream's own u1, imported
      - upstream.output1#v1                  # upstream's own v1
      - upstream.inner.output2#upstream_v1   # inner's output2, as upstream's v1 builds it
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a, subanalysis.decision1: a, subanalysis.inner.decision2: a}
  u2:
    decisions: {decision1: b, subanalysis.decision1: b, subanalysis.inner.decision2: b}
  upstream_u1: {analysis: upstream, universe: u1}
  upstream_v1: {analysis: upstream, universe: v1}
findings:
  insight1:
    claim: The decision of subanalysis changes its output.
    evidence: [{artifact: subanalysis.output1}]
"""
"""The root, with `output5`, and a finding citing `subanalysis.output1` without a pin; `%s` is
`upstream`'s declaration (`by_url`). `subanalysis` is a folder, reached by its name."""

ROOT_ID, SUB_ID = Identity(""), Identity("subanalysis")

PINNING = {
    "data/input1.csv": "1\n",
    "subanalysis/astra.yaml": SUBANALYSIS,
    "subanalysis/data/input1.csv": "2\n",
    "subanalysis/inner/astra.yaml": INNER,
    "subanalysis/inner/data/input2.csv": "3\n",
}
"""The files of the stack whose root is `ROOT`, but the root's own."""


def context(top: Path, folder: str = "") -> Context:
    stack = bind(WorktreeReader(top, Repository(top)), folder)[0]
    assert stack is not None
    return Context(stack, Catalogue.load())


def scope(top: Path, folder: str = "") -> list[tuple[str, str, str | None]]:
    """Each result in scope, in the order reached: the analysis that declares its output, the
    output's id, and its universe's own id, None for a result built once."""
    return [
        (str(output.analysis), output.id, None if universe is None else universe.id)
        for output, universe in context(top, folder).scope
    ]


def from_commit(top: Path) -> Identity:
    """The root of the one repository read at a commit in the stack whose root is `top`,
    `upstream` or `lib`."""
    (found,) = {root for root in context(top).runs if root.commit is not None}
    return found


@pytest.fixture(scope="module")
def worked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"}
    return repository(tmp_path_factory.mktemp("worked"), files)


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    upstream = by_url(tmp_path_factory.mktemp("upstream"), UPSTREAM)
    files = {**PINNING, "astra.yaml": ROOT % upstream}
    return repository(tmp_path_factory.mktemp("pinning"), files)


def test_the_worked_example_has_its_three_results_in_scope(worked: Path) -> None:
    """`output1`'s results in `u1` and in `u2`, and `output2`'s, built once; `output2` and the
    finding citing it add none. Each has one place, in the folder of its output's analysis."""
    assert scope(worked) == [
        (".", "output1", "u1"),
        (".", "output1", "u2"),
        (".", "output2", None),
    ]
    assert [(r.id, r.address, r.record_path, r.file_path) for r in api.resolve(worked).results] == [
        ("output1#u1", "output1#u1", ".astra/records/u1/output1.json", "results/u1/output1.json"),
        ("output1#u2", "output1#u2", ".astra/records/u2/output1.json", "results/u2/output1.json"),
        ("output2", "output2", ".astra/records/output2.json", "results/output2.csv"),
    ]


def test_each_repositorys_universes_are_judged_from_its_own_root(pinning: Path) -> None:
    """The stack reads in two repositories, the working tree's and `upstream`'s at its commit:
    each has a run from its own root. The root's reads its own universes and, through the pins
    of `output5`, `upstream`'s own `u1`, by the import, and `v1`, with no entry `v1` at the
    root; a universe uses only decisions of its own repository, so the root's use
    `subanalysis.decision1` and `subanalysis`'s `inner`'s, which `unread` and `inner`'s own
    `output2` list though nothing reads them, and `upstream`'s own use those of its tree."""
    found = context(pinning)
    up = from_commit(pinning)
    assert list(found.runs) == [ROOT_ID, up]
    run = found.run
    assert run is not None and run.root == ROOT_ID
    read_in = {universe for _, universe in run.reads if universe is not None}
    assert {(str(u.analysis), u.id) for u in read_in} == {
        (".", "u1"),
        (".", "u2"),
        (str(up), "u1"),
        (str(up), "v1"),
    }
    assert {(str(d.analysis), d.id) for d in found.used(Element(ROOT_ID, "universe", "u1"))} == {
        (".", "decision1"),
        ("subanalysis", "decision1"),
        ("subanalysis/inner", "decision2"),
    }
    inner = Identity("inner", up.commit)
    assert found.used(Element(up, "universe", "v1")) == {
        Element(up, "decision", "decision1"),
        Element(inner, "decision", "decision2"),
    }
    assert [pin.universe.id for pin in run.pins] == ["u1", "v1", "v1"]


def test_each_result_in_scope_is_kept_by_the_analysis_that_declares_its_output(
    pinning: Path,
) -> None:
    """The root's outputs, `output5` once; `subanalysis.output1` in each of the root's
    universes, a result of `subanalysis`, kept in its folder under the output's own id, as are
    `unread` and `inner`'s `output2`, which nothing reads or cites; `output1` in `upstream`'s
    own `u1` and `v1`, and its `inner`'s `output2` in `v1`, each kept in its own folder at
    `upstream`'s commit, whatever the root's file calls the universe. What nothing here reads
    of `upstream`, its `unread`, is in its own scope, not this repository's."""
    up = from_commit(pinning)
    assert set(scope(pinning)) == {
        (".", "output1", "u1"),
        (".", "output1", "u2"),
        (".", "output5", None),
        ("subanalysis", "output1", "u1"),
        ("subanalysis", "output1", "u2"),
        ("subanalysis", "unread", "u1"),
        ("subanalysis", "unread", "u2"),
        ("subanalysis/inner", "output2", "u1"),
        ("subanalysis/inner", "output2", "u2"),
        (str(up), "output1", "u1"),
        (str(up), "output1", "v1"),
        (f"inner at {up.commit}", "output2", "v1"),
    }
    results = {result.id: result for result in api.resolve(pinning).results}
    assert sorted(results) == [
        "output1#u1",
        "output1#u2",
        "output5",
        "subanalysis.inner.output2#u1",
        "subanalysis.inner.output2#u2",
        "subanalysis.output1#u1",
        "subanalysis.output1#u2",
        "subanalysis.unread#u1",
        "subanalysis.unread#u2",
        "upstream.inner.output2#v1",
        "upstream.output1#u1",
        "upstream.output1#v1",
    ]
    staged = results["subanalysis.output1#u1"]
    assert (staged.address, staged.record_path, staged.file_path, staged.commit) == (
        "output1#u1",
        "subanalysis/.astra/records/u1/output1.json",
        "subanalysis/results/u1/output1.json",
        None,
    )
    inner = results["upstream.inner.output2#v1"]
    assert (inner.address, inner.record_path, inner.file_path) == (
        "output2#v1",
        "inner/.astra/records/v1/output2.json",
        "inner/results/v1/output2.json",
    )
    assert inner.commit is not None and inner.commit.id == up.commit


def test_a_stack_read_in_its_own_universes_and_anothers_validates(pinning: Path) -> None:
    """Every pin of `output5` reads a universe of the repository that holds what it reads, and
    each of the root's universes selects `inner`'s decision, which only outputs nothing reads
    use: a key for it is no `UNUSED_DECISION`."""
    assert api.validate(pinning).diagnostics == ()


def test_the_scope_is_the_repositorys_whichever_analysis_is_asked_for(pinning: Path) -> None:
    """Asked for `subanalysis` or for its `inner`, the stack is still the repository's, with
    the root whose universes there are: the results in scope are the same, each under its
    address from the root, and nothing is left out of scope."""
    whole = api.resolve(pinning)
    for folder in ("subanalysis", "subanalysis/inner"):
        assert scope(pinning, folder) == scope(pinning)
        asked = api.resolve(pinning / folder)
        assert [result.id for result in asked.results] == [result.id for result in whole.results]
        assert not [note for note in asked.notes if note.code == "OUT_OF_SCOPE"]


# --- what nothing reads ---

UNREAD = """spec_version: "0.1.0"
analyses:
  top: {path: ../..}
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  varying:
    type: metric
    format: json
    decisions: [decision2]
    recipe:
      command: python make.py '{decisions.decision2}' '{output}'
  shared:
    type: metric
    format: json
    decisions: [top.decision1]
    recipe:
      command: python make.py '{decisions.top.decision1}' '{output}'
  fixed:
    type: data
    format: csv
    recipe:
      command: python make.py '{output}'
"""
"""`drafts/stage`, which nothing names: an output made with its own decision, one with the
root's, through an alias, and one built once."""

UNREAD_ROOT = """spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  result:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
universes:
  u1:
    decisions: {decision1: a, drafts.stage.decision2: a}
  u2:
    decisions: {decision1: b, drafts.stage.decision2: b}
"""
"""A root that reads nothing of `drafts/stage`, and whose universes select its decision."""


def test_an_output_nothing_reads_is_in_scope_where_it_is_built(tmp_path: Path) -> None:
    """Results *results in scope*, and case 153: an output needs no reference from the root to
    be in scope. Each recipe output of `drafts/stage` is a starting point like the root's own:
    built once, or in each of the root's universes, and kept in its own folder."""
    top = repository(tmp_path, {"astra.yaml": UNREAD_ROOT, "drafts/stage/astra.yaml": UNREAD})
    assert api.validate(top).diagnostics == ()
    assert scope(top) == [
        (".", "result", "u1"),
        (".", "result", "u2"),
        ("drafts/stage", "varying", "u1"),
        ("drafts/stage", "varying", "u2"),
        ("drafts/stage", "shared", "u1"),
        ("drafts/stage", "shared", "u2"),
        ("drafts/stage", "fixed", None),
    ]
    results = {result.id: result for result in api.resolve(top).results}
    assert sorted(results) == [
        "drafts.stage.fixed",
        "drafts.stage.shared#u1",
        "drafts.stage.shared#u2",
        "drafts.stage.varying#u1",
        "drafts.stage.varying#u2",
        "result#u1",
        "result#u2",
    ]
    assert results["drafts.stage.varying#u2"].record_path == (
        "drafts/stage/.astra/records/u2/varying.json"
    )
    assert results["drafts.stage.fixed"].file_path == "drafts/stage/results/fixed.csv"


def test_a_decision_only_an_output_nothing_reads_uses_must_be_selected(tmp_path: Path) -> None:
    """Elements *a shared decision*, and case 154: each universe where an output nothing reads
    is built selects the decisions it uses. `u2`, without a key for `drafts.stage.decision2`,
    breaks `MISSING_DECISION` at the root, which names the decision by its address from there;
    with the key, as in `u1`, it is a decision the universe uses, not one no branch does."""
    root = UNREAD_ROOT.replace("{decision1: b, drafts.stage.decision2: b}", "{decision1: b}")
    top = repository(tmp_path, {"astra.yaml": root, "drafts/stage/astra.yaml": UNREAD})
    for asked in (top, top / "drafts" / "stage"):
        report = api.validate(asked)
        assert [(d.code, d.location.file, d.location.pointer) for d in report.diagnostics] == [
            ("MISSING_DECISION", "astra.yaml", "/universes/u2/decisions")
        ]
        assert "`u2` selects nothing for `drafts.stage.decision2`" in report.diagnostics[0].message
    found = context(top)
    used = found.used(Element(ROOT_ID, "universe", "u1"))
    assert Element(Identity("drafts/stage"), "decision", "decision2") in used


def test_an_output_only_a_switch_case_names_is_in_scope_where_the_case_is_taken(
    tmp_path: Path,
) -> None:
    """Results *starting points*: a recipe output that a switch case in the repository names is
    no starting point, whichever analysis writes the case. `chooser`'s `model`, a switch
    nothing reads, is one, and takes `fast.fit` in `u1` and `slow.fit` in `u2`: each is in scope
    in that universe alone, which alone uses its decision, so `u1` needn't set `slow.decision5`
    and is warned if it does."""
    fit = (
        'spec_version: "0.1.0"\ndecisions:\n  decision5:\n    options: {x: {}, y: {}}\n'
        "outputs:\n  fit:\n    type: data\n    format: csv\n    decisions: [decision5]\n"
        "    recipe:\n      command: python fit.py '{decisions.decision5}' '{output}'\n"
    )
    chooser = (
        'spec_version: "0.1.0"\nanalyses:\n  top: {path: ..}\noutputs:\n  model:\n'
        "    switch: top.decision1\n    cases: {a: top.fast.fit, b: top.slow.fit}\n"
    )
    root = (
        'spec_version: "0.1.0"\ndecisions:\n  decision1:\n    options: {a: {}, b: {}}\n'
        "universes:\n"
        "  u1:\n    decisions: {decision1: a, fast.decision5: x}\n"
        "  u2:\n    decisions: {decision1: b, slow.decision5: y}\n"
    )
    files = {
        "astra.yaml": root,
        "chooser/astra.yaml": chooser,
        "fast/astra.yaml": fit,
        "slow/astra.yaml": fit,
    }
    top = repository(tmp_path / "taken", files)
    assert api.validate(top).diagnostics == ()
    assert scope(top) == [("fast", "fit", "u1"), ("slow", "fit", "u2")]
    assert [result.id for result in api.resolve(top).results] == ["fast.fit#u1", "slow.fit#u2"]
    both = "fast.decision5: x, slow.decision5: x}"
    files["astra.yaml"] = root.replace("fast.decision5: x}", both)
    report = api.validate(repository(tmp_path / "set", files))
    assert [(d.code, d.level, d.location.key) for d in report.diagnostics] == [
        ("INACTIVE_DECISION", "warning", "slow.decision5")
    ]


STAGE = """\
spec_version: "0.1.0"
analyses:
  lib: %s
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  stage_out:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
"""
"""`stage`, with no universes, which declares `lib`, `UPSTREAM` at the top of a repository of
its own, by `url` and `commit` (`by_url`)."""

READING_LIB = """\
spec_version: "0.1.0"
outputs:
  compared:
    type: table
    format: csv
    inputs:
      - stage.lib.output1#v1          # lib's own v1
      - stage.stage_out#lib_v1        # NOT_BUILT_IN_UNIVERSE
    recipe:
      command: python make.py '{output}'
universes:
  lib_v1: {analysis: stage.lib, universe: v1}
"""
"""A root with no universes of its own, reading `stage.lib.output1` and `stage.stage_out` in
`lib`'s `v1`."""


@pytest.fixture(scope="module")
def reading_lib(tmp_path_factory: pytest.TempPathFactory) -> Path:
    lib = by_url(tmp_path_factory.mktemp("lib"), UPSTREAM)
    files = {"astra.yaml": READING_LIB, "stage/astra.yaml": STAGE % lib}
    return repository(tmp_path_factory.mktemp("reading_lib"), files)


def test_a_pin_names_a_universe_of_the_repository_that_supplies_what_it_reads(
    reading_lib: Path,
) -> None:
    """At a root with no `v1`, `stage.lib.output1#v1` names `lib`'s `v1`, since `output1` is
    `lib`'s output, though it is read through the folder `stage` and its alias: its result is
    `lib`'s, in `lib`'s own universe."""
    lib = from_commit(reading_lib)
    found = context(reading_lib).scope
    assert found[0] == (Element(ROOT_ID, "output", "compared"), None)
    assert (Element(lib, "output", "output1"), Element(lib, "universe", "v1")) in found


def test_an_output_pinned_to_another_repositorys_universe_breaks_not_built_in_universe(
    reading_lib: Path,
) -> None:
    """The root's pin through `stage.lib` to `lib`'s own `v1` breaks no rule;
    `stage.stage_out#lib_v1` breaks NOT_BUILT_IN_UNIVERSE alone, since `stage_out`, built per
    universe, is the working tree's, and `lib`'s `v1` builds only what `lib` holds at its
    commit. Nothing more follows from what `stage_out` lists there."""
    report = api.validate(reading_lib)
    assert [(d.code, d.location.file, d.location.pointer) for d in report.diagnostics] == [
        ("NOT_BUILT_IN_UNIVERSE", "astra.yaml", "/outputs/compared/inputs/1"),
    ]


# --- one result, by whichever address reads it ---

TWO_ADDRESSES = """\
spec_version: "0.1.0"
analyses:
  inner: {path: stage/inner}
outputs:
  comparison:
    type: report
    format: txt
    inputs: [inner.output2#u1, stage.inner.output2#u1, inner.output2#u2]
    recipe:
      command: cat {inputs} > '{output}'
universes:
  u1: {decisions: {stage.inner.decision2: a}}
  u2: {derived_from: u1, decisions: {inner.decision2: b}}
"""
"""Case 056: `stage/inner` read by its folders' names and through the alias `inner`, with `u2`
replacing by the alias the decision `u1` set by the folders' names."""


def test_one_result_read_by_two_addresses_is_one_result_in_scope(tmp_path: Path) -> None:
    """An alias and the folders' names resolve to one output, so its result in `u1` is in scope
    once, with one place, in the folder that declares the output; the two entries that read it
    keep their own spellings, and read that one result."""
    files = {
        "astra.yaml": TWO_ADDRESSES,
        "stage/inner/astra.yaml": INNER,
        "stage/inner/data/input2.csv": "3\n",
    }
    top = repository(tmp_path, files)
    assert api.validate(top).diagnostics == ()
    assert scope(top) == [
        (".", "comparison", None),
        ("stage/inner", "output2", "u1"),
        ("stage/inner", "output2", "u2"),
    ]
    results = {result.id: result for result in api.resolve(top).results}
    assert sorted(results) == ["comparison", "stage.inner.output2#u1", "stage.inner.output2#u2"]
    assert [(source.entry, source.result) for source in results["comparison"].inputs] == [
        ("inner.output2#u1", "stage.inner.output2#u1"),
        ("stage.inner.output2#u1", "stage.inner.output2#u1"),
        ("inner.output2#u2", "stage.inner.output2#u2"),
    ]
    assert results["stage.inner.output2#u1"].record_path == (
        "stage/inner/.astra/records/u1/output2.json"
    )
