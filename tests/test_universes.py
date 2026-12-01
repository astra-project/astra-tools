"""Universes: their selections, and `UNKNOWN_DERIVED_FROM`, `DERIVED_FROM_CYCLE`,
`EXCLUDED_OPTION_SELECTED`, `DUPLICATE_ELEMENT` and `MISSING_DECISION`, and what is still checked
for a universe with no selections; and `UNIVERSES_IN_SUB_ANALYSIS`, on small stacks of their own.

The first stacks share the analysis's two decisions and `subanalysis`, a sub-analysis whose
decision its universes set. The keeping one has `u1`, `u2` and `u3`; the breaking one, a universe
for each way to break a rule. Then come sub-analyses declared through others and spelled two
ways, and universes at a commit.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis import rules
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.analysis.universes import Selection, selections, written
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import by_url, head, repository
from tests.spec import SPEC

SUBANALYSIS = """\
spec_version: "0.1.0"
inputs:
  input1:
    path: data/input1.csv
decisions:
  decision1:
    options:
      a: {}
      b: {}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: python src/output1.py '{inputs.input1}' '{decisions.decision1}' '{output}'
"""
"""The sub-analysis `subanalysis`."""

ROOT = """\
spec_version: "0.1.0"
analyses:
  subanalysis: {path: subanalysis}
decisions:
  decision1:
    rationale: Both are reasonable, and they may give different results.
    options:
      a: {}
      b: {}
  decision2:
    options:
      a: {}
      b: {}
      c:
        excluded: It needs data this analysis doesn't have.
outputs:
  output1:
    type: metric
    format: json
    inputs: [subanalysis.output1]
    decisions: [decision1, decision2]
    recipe:
      command: >-
        python src/output1.py '{inputs.subanalysis.output1}' '{decisions.decision1}'
        '{decisions.decision2}' '{output}'
universes:
  u1:
    decisions: {decision1: a, decision2: a, subanalysis.decision1: a}
  u2:
    derived_from: u1
    decisions: {decision1: b, decision2: b}
"""
"""Two decisions, one with an excluded option; `u1`, and `u2` derived from it."""

KEPT = (
    ROOT
    + """\
  u3:
    derived_from: u2
    decisions: {decision1: a}   # changes the decision1 it takes
"""
)

BROKEN = (
    ROOT
    + """\
  excluded:
    decisions: {decision1: a, decision2: c, subanalysis.decision1: a}
  takes:
    derived_from: excluded
    decisions: {subanalysis.decision1: b}
  unknown:
    derived_from: u9
    decisions: {decision1: a, decision9: a}
  loop1: {derived_from: loop2}
  loop2: {derived_from: loop1}
  itself: {derived_from: itself}
  reaches:
    derived_from: loop1
    decisions: {decision1: a}
"""
)

FILES = {
    "subanalysis/astra.yaml": SUBANALYSIS,
    "subanalysis/data/input1.csv": "1,2\n",
    "subanalysis/src/output1.py": "",
    "src/output1.py": "",
}

CHECKED = rules.universes.CODES
"""The codes of the rules on universes."""

TOP = Identity("")


def universe(id_: str) -> Element:
    return Element(TOP, "universe", id_)


def selected(selection: Selection | None) -> dict[str, str | None]:
    assert selection is not None
    return {str(entry.key): entry.option for entry in selection.entries}


def found(report: api.ValidationReport) -> list[tuple[str, str, str | None]]:
    return [
        (d.code, d.location.pointer, d.location.key)
        for d in report.diagnostics
        if d.code in CHECKED
    ]


def selecting(top: Path) -> Mapping[Element, Selection | None]:
    """Every universe's selections, in the stack of the analysis at `top`."""
    stack = bind(WorktreeReader(top, Repository(top)))[0]
    assert stack is not None
    return selections(stack, written(stack))


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("kept"), {"astra.yaml": KEPT, **FILES})


@pytest.fixture(scope="module")
def broken(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("broken"), {"astra.yaml": BROKEN, **FILES})


@pytest.fixture(scope="module")
def broken_report(broken: Path) -> api.ValidationReport:
    return api.validate(broken)


# --- The selections ---


def test_the_selections_resolve_derived_from(kept: Path) -> None:
    """Once `derived_from` is resolved, u2 takes `subanalysis.decision1`, and u3 changes
    `decision1` and takes the rest."""
    found = selecting(kept)
    assert selected(found[universe("u1")]) == {
        "decision1": "a",
        "decision2": "a",
        "subanalysis.decision1": "a",
    }
    assert selected(found[universe("u2")]) == {
        "decision1": "b",
        "decision2": "b",
        "subanalysis.decision1": "a",
    }
    assert selected(found[universe("u3")]) == {
        "decision1": "a",
        "decision2": "b",
        "subanalysis.decision1": "a",
    }


def test_the_kept_universes_break_no_rule_on_universes(kept: Path) -> None:
    assert found(api.validate(kept)) == []


# --- The rules on universes ---


def test_each_rule_on_universes_is_broken(broken_report: api.ValidationReport) -> None:
    """An excluded option, selected or taken; a `derived_from` naming no universe; and each
    universe on a loop."""
    assert found(broken_report) == [
        ("EXCLUDED_OPTION_SELECTED", "/universes/excluded/decisions", "decision2"),
        ("EXCLUDED_OPTION_SELECTED", "/universes/takes/derived_from", None),
        ("UNKNOWN_DERIVED_FROM", "/universes/unknown/derived_from", None),
        ("DERIVED_FROM_CYCLE", "/universes/loop1/derived_from", None),
        ("DERIVED_FROM_CYCLE", "/universes/loop2/derived_from", None),
        ("DERIVED_FROM_CYCLE", "/universes/itself/derived_from", None),
    ]
    assert all(d.level == "error" for d in broken_report.diagnostics if d.code in CHECKED)


def test_a_taken_selection_is_reported_at_derived_from(
    broken_report: api.ValidationReport,
) -> None:
    """`takes` takes `decision2: c` from `excluded`; the place where that key is written is
    related."""
    (diagnostic,) = [
        d for d in broken_report.diagnostics if d.location.pointer.startswith("/universes/takes")
    ]
    assert (diagnostic.location.line, diagnostic.location.column) == (35, 19)
    assert [(r.pointer, r.key) for r in diagnostic.related] == [
        ("/universes/excluded/decisions", "decision2")
    ]
    assert diagnostic.message == (
        "`takes` takes `decision2: c` from `excluded`, which is excluded: It needs data this "
        "analysis doesn't have."
    )


def test_a_universe_with_no_selections_has_its_own_decisions_checked(
    broken: Path, broken_report: api.ValidationReport
) -> None:
    """`unknown`, the loop and `reaches`, which only reaches it, have none, so `unknown`'s
    unset `decision2` isn't MISSING_DECISION; UNRESOLVED_ADDRESS is still checked on its own
    `decisions`."""
    found = selecting(broken)
    for id_ in ("unknown", "loop1", "loop2", "itself", "reaches"):
        assert found[universe(id_)] is None
    reported = {
        (d.code, d.location.key)
        for d in broken_report.diagnostics
        if d.location.pointer.startswith(("/universes/unknown/", "/universes/reaches/"))
    }
    assert reported == {
        ("UNKNOWN_DERIVED_FROM", None),
        ("UNRESOLVED_ADDRESS", "decision9"),
    }


NO_SELECTIONS = """\
spec_version: "0.1.0"
analyses:
  subanalysis: {path: subanalysis}
  again: {path: subanalysis}
  self: {path: .}
decisions:
  decision1:
    options: {a: {}, b: {}}
  decision2:
    options: {a: {}, b: {}}
outputs:
  result:
    type: metric
    format: json
    decisions: [decision1, decision2]
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a, decision2: a}
  unknown:
    derived_from: u9
    decisions: {subanalysis.decision1: a, again.decision1: a, self.decision1: a, decision2: z}
"""
"""A universe with no selections whose own keys break each rule still checked on them, through
`subanalysis` and `again`, two declarations of one folder, and `self`, the analysis itself; and
a `u1` that leaves the sub-analysis's decision unset, though nothing lists it."""


def test_a_universe_with_no_selections_checks_its_own_keys(tmp_path: Path) -> None:
    """`unknown` has no selections, but UNKNOWN_OPTION (`decision2: z`) and DUPLICATE_ELEMENT
    (`again.decision1` spells `subanalysis.decision1`) are still checked on its own `decisions`;
    `self.decision1` spells the analysis's own `decision1`, which `unknown` sets once. `u1`
    leaves `subanalysis`'s `decision1` unset, which breaks MISSING_DECISION though no output
    lists it (case 089); the message spells it by its shortest address, the first in
    alphabetical order among equals."""
    top = repository(tmp_path, {**FILES, "astra.yaml": NO_SELECTIONS})
    report = api.validate(top)
    assert sorted((d.code, d.location.pointer, d.location.key) for d in report.diagnostics) == [
        ("DUPLICATE_ELEMENT", "/universes/unknown/decisions", "again.decision1"),
        ("MISSING_DECISION", "/universes/u1/decisions", None),
        ("UNKNOWN_DERIVED_FROM", "/universes/unknown/derived_from", None),
        ("UNKNOWN_OPTION", "/universes/unknown/decisions/decision2", None),
    ]
    assert next(d.message for d in report.diagnostics if d.code == "MISSING_DECISION") == (
        "`u1` selects nothing for `again.decision1`: a universe sets every decision of the "
        "analysis and of its sub-analyses"
    )


# --- Sub-analyses through others, spelled two ways ---

OUTPUT = """\
outputs:
  %s:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
"""

INNER = (
    """spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
"""
    + OUTPUT % "inner_result"
)

STAGE = """spec_version: "0.1.0"
analyses:
  inner: {path: inner}
  parent: {path: ..}
decisions:
  d:
    options:
      a: {}
      b: {}
      c: {excluded: It isn't what stage is for.}
""" + (OUTPUT % "stage_result").replace(
    "    recipe:", "    decisions: [d, inner.d, parent.decision1]\n    recipe:"
)
"""`stage`: a sub-analysis, declaring `inner` and its parent."""

STAGED = (
    """spec_version: "0.1.0"
analyses:
  stage: {path: stage}
  inner: {path: stage/inner}
decisions:
  decision1:
    options: {a: {}, b: {}}
"""
    + (OUTPUT % "result").replace("    recipe:", "    decisions: [decision1]\n    recipe:")
    + """\
universes:
  u1:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a}
  u2:
    decisions: {decision1: b, stage.d: a, inner.d: b}
  u3:
    derived_from: u1
    decisions: {inner.d: b}
"""
)
"""`inner`, a sub-analysis declared by the analysis and by `stage`: `stage.inner.d` and
`inner.d` spell one decision."""

STAGED_BROKEN = (
    STAGED
    + """\
  two_keys:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, inner.d: a}
  unset:
    decisions: {decision1: b}
  excluded:
    decisions: {decision1: a, stage.parent.stage.d: c, inner.d: a}
"""
)


def staged(top: Path, text: str) -> Path:
    files = {"astra.yaml": text, "stage/astra.yaml": STAGE, "stage/inner/astra.yaml": INNER}
    return repository(top, files)


def test_a_decision_is_set_under_any_of_its_spellings(tmp_path: Path) -> None:
    """`stage.inner.d` and `inner.d` spell one decision, set under either in different
    universes; `u3` changes the one it takes under its other spelling."""
    top = staged(tmp_path, STAGED)
    assert found(api.validate(top)) == []
    assert selected(selecting(top)[universe("u3")]) == {
        "decision1": "a",
        "stage.d": "a",
        "inner.d": "b",
    }


def test_the_rules_hold_through_sub_analyses(tmp_path: Path) -> None:
    """Two own keys spelling one decision, even selecting one option (DUPLICATE_ELEMENT); a
    universe that leaves unset the decisions of the sub-analyses (MISSING_DECISION), each spelled
    by its shortest address; and an excluded option selected through `stage.parent.stage.d`,
    which spells `stage.d`."""
    report = api.validate(staged(tmp_path, STAGED_BROKEN))
    assert found(report) == [
        ("DUPLICATE_ELEMENT", "/universes/two_keys/decisions", "inner.d"),
        ("MISSING_DECISION", "/universes/unset/decisions", None),
        ("MISSING_DECISION", "/universes/unset/decisions", None),
        ("EXCLUDED_OPTION_SELECTED", "/universes/excluded/decisions", "stage.parent.stage.d"),
    ]
    (duplicate,) = [d for d in report.diagnostics if d.code == "DUPLICATE_ELEMENT"]
    assert "`inner.d` and `stage.inner.d` spell one decision" in duplicate.message
    assert [(r.pointer, r.key) for r in duplicate.related] == [
        ("/universes/two_keys/decisions", "stage.inner.d")
    ]
    missing = [d.message.split("`")[3] for d in report.diagnostics if d.code == "MISSING_DECISION"]
    assert missing == ["stage.d", "inner.d"]


def test_examples_iris_pipeline_sets_every_decision(tmp_path: Path) -> None:
    """astra-spec's `examples/iris_pipeline`: the analysis's universes set every decision of
    both stages, and `mlp_svm` takes the rest from `baseline`."""
    shutil.copytree(SPEC / "examples" / "iris_pipeline", tmp_path / "pipeline")
    top = repository(tmp_path / "pipeline", {})
    assert found(api.validate(top)) == []


# --- Universes at a commit ---

DECIDED = (
    """spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
  e:
    options: {a: {}, b: {}}
"""
    + (OUTPUT % "out").replace("    recipe:", "    decisions: [d]\n    recipe:")
    + "universes:\n  v1:\n    decisions: {d: a}\n"
)
"""An analysis whose `v1` leaves `e`, which nothing lists, unset."""


def test_an_analysis_from_a_commit_is_judged_on_its_own_universes(tmp_path: Path) -> None:
    """A remote's universes set the decisions of the remote and its sub-analyses: `v1` breaking
    MISSING_DECISION is reported in the remote's file, at its commit."""
    remote = by_url(tmp_path / "remote", {"astra.yaml": DECIDED})
    at = remote.split("commit: '")[1].rstrip("'}")
    text = f'spec_version: "0.1.0"\nanalyses:\n  remote: {remote}\n'
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": text}))
    assert [(d.code, d.location.file, d.location.commit) for d in report.diagnostics] == [
        ("MISSING_DECISION", "astra.yaml", at)
    ]
    assert "`v1` selects nothing for `e`" in report.diagnostics[0].message


# --- A sub-analysis's universes: UNIVERSES_IN_SUB_ANALYSIS ---


DECIDING = """\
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
universes:
  v1:
    decisions: {d: a}
"""
"""An analysis with a universe `v1` of its own, which sets its decision."""

PLAIN = 'spec_version: "0.1.0"\n'
"""An analysis with nothing in it."""


def declaring(analyses: str, text: str = DECIDING) -> str:
    """`text`, which declares `analyses` (a flow map)."""
    return text.replace('spec_version: "0.1.0"\n', f'spec_version: "0.1.0"\nanalyses: {analyses}\n')


def in_sub_analysis(report: api.ValidationReport) -> list[tuple[str, str, str | None, str | None]]:
    """Each UNIVERSES_IN_SUB_ANALYSIS, as its file, its pointer, its key and its commit."""
    return [
        (d.location.file, d.location.pointer, d.location.key, d.location.commit)
        for d in report.diagnostics
        if d.code == "UNIVERSES_IN_SUB_ANALYSIS"
    ]


def test_an_entry_of_a_sub_analysiss_universes_breaks_universes_in_sub_analysis(
    tmp_path: Path,
) -> None:
    """`stage`, in a folder below the top of its repository, is a sub-analysis: each entry of its
    `universes` is an error, reported at its key in `stage`'s file, and judged by no other rule
    on universes, whichever folder of the repository the analysis is validated from (case
    130)."""
    files = {"astra.yaml": declaring("{stage: {path: stage}}", PLAIN), "stage/astra.yaml": DECIDING}
    top = repository(tmp_path, files)
    for folder in (top, top / "stage"):
        report = api.validate(folder)
        assert [d.code for d in report.diagnostics] == ["UNIVERSES_IN_SUB_ANALYSIS"]
        assert in_sub_analysis(report) == [("stage/astra.yaml", "/universes", "v1", None)]
        assert report.diagnostics[0].level == "error"


def test_a_sub_analysiss_universe_at_a_commit_is_reported_at_that_commit(tmp_path: Path) -> None:
    """Analyses from a commit are judged by the rule too: the universe is reported in the
    sub-analysis's file at that commit, read through the analysis at the top there."""
    first = {"astra.yaml": declaring("{study: {path: study}}", PLAIN), "study/astra.yaml": DECIDING}
    top = repository(tmp_path, first)
    commit = head(top)
    report = api.validate(
        repository(
            top, {"astra.yaml": declaring(f"{{old: {{path: ., commit: '{commit}'}}}}", PLAIN)}
        )
    )
    assert in_sub_analysis(report) == [("study/astra.yaml", "/universes", "v1", commit)]
    assert [d.code for d in report.diagnostics if d.location.commit is None] == []


def test_universes_in_sub_analysis_names_the_top_from_the_sub_analysiss_folder(
    tmp_path: Path,
) -> None:
    """The analysis at the top sets a sub-analysis's decisions: the message names it as a path
    from the sub-analysis's folder, advises moving the entry there, and an analysis that needs
    universes of its own to its own repository."""
    files = {
        "astra.yaml": declaring("{inner: {path: stage/inner}}", PLAIN),
        "stage/inner/astra.yaml": DECIDING,
    }
    (diagnostic,) = api.validate(repository(tmp_path, files)).diagnostics
    assert diagnostic.message.startswith(
        "`v1` is in the `universes` of a sub-analysis, which has none: the analysis at the top "
        "of its repository, `../..` from its folder, sets its decisions. Move `v1` there;"
    )
    assert diagnostic.message.endswith(
        "an analysis that needs universes of its own goes in its own repository, declared by "
        "`url` and `commit`"
    )


def test_the_top_keeps_universes_in_sub_analysis(tmp_path: Path) -> None:
    """The analysis at the top of its repository has universes of its own, whether a
    sub-analysis declares it or not, and whichever folder it is validated from."""
    files = {
        "astra.yaml": declaring("{stage: {path: stage}}"),
        "stage/astra.yaml": declaring("{parent: {path: ..}}", PLAIN),
    }
    top = repository(tmp_path, files)
    for folder in (top, top / "stage"):
        assert api.validate(folder).diagnostics == ()
