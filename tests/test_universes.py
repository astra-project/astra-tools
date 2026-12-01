"""Universes: effective selections, and `UNKNOWN_DERIVED_FROM`, `DERIVED_FROM_CYCLE` and
`EXCLUDED_OPTION_SELECTED`, and what is still checked for a universe with no effective
selection; `UNIVERSES_IN_SUB_ANALYSIS`, on small stacks of their own; and `DUPLICATE_ELEMENT` and
`MISSING_DECISION` on keys through declarations, with what isn't checked through an undetermined
analysis, a name that names nothing or a declaration with a `commit`.

The first stacks share the root's two decisions and `subanalysis`, whose decision the root's
universes set. The keeping one has `u1`, `u2` and `u3`; the breaking one, a universe for each way
to break a rule. The nested ones hold `stage`, which declares `inner`, `again: {path: .}` and
`parent: {path: ..}`, with the root declaring `inner` a second time.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis import rules
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.analysis.universes import Selection, selections, written
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import head, repository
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
"""The declared analysis `subanalysis`."""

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
    decisions: {decision1: a}   # replaces the decision1 it inherits
"""
)

BROKEN = (
    ROOT
    + """\
  excluded:
    decisions: {decision1: a, decision2: c, subanalysis.decision1: a}
  inherits:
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

ROOT_ID = Identity("")


def universe(id_: str) -> Element:
    return Element(ROOT_ID, "universe", id_)


def selected(selection: Selection | None) -> dict[str, str | None]:
    assert selection is not None
    return {str(entry.key): entry.option for entry in selection.entries}


def found(report: api.ValidationReport) -> list[tuple[str, str, str | None]]:
    return [
        (d.code, d.location.pointer, d.location.key)
        for d in report.diagnostics
        if d.code in CHECKED
    ]


def effective(top: Path) -> Mapping[Element, Selection | None]:
    """Every universe's effective selection, in the stack whose root is `top`."""
    stack = bind(WorktreeReader(top, Repository(top)), "")[0]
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


# --- The effective selection ---


def test_the_effective_selections_resolve_derived_from(kept: Path) -> None:
    """Once `derived_from` is resolved, u2 inherits `subanalysis.decision1`, and u3
    replaces `decision1` and inherits the rest."""
    found = effective(kept)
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


def test_the_kept_universes_break_no_rule_on_selections(kept: Path) -> None:
    """`u1`, `u2` and `u3` select no excluded option, whether they set it or inherit it."""
    assert found(api.validate(kept)) == []


# --- The rules on universes ---


def test_each_rule_on_selections_is_broken(broken_report: api.ValidationReport) -> None:
    """An excluded option, set or inherited; a `derived_from` naming no universe; and each
    universe on a loop."""
    assert [f for f in found(broken_report) if f[0] != "MISSING_DECISION"] == [
        ("EXCLUDED_OPTION_SELECTED", "/universes/excluded/decisions", "decision2"),
        ("EXCLUDED_OPTION_SELECTED", "/universes/inherits/derived_from", None),
        ("UNKNOWN_DERIVED_FROM", "/universes/unknown/derived_from", None),
        ("DERIVED_FROM_CYCLE", "/universes/loop1/derived_from", None),
        ("DERIVED_FROM_CYCLE", "/universes/loop2/derived_from", None),
        ("DERIVED_FROM_CYCLE", "/universes/itself/derived_from", None),
    ]
    assert all(d.level == "error" for d in broken_report.diagnostics if d.code in CHECKED)


def test_an_inherited_selection_is_reported_at_derived_from(
    broken_report: api.ValidationReport,
) -> None:
    """`inherits` inherits `decision2: c` from `excluded`; the place where that key is written
    is related."""
    (diagnostic,) = [
        d for d in broken_report.diagnostics if d.location.pointer.startswith("/universes/inherits")
    ]
    assert (diagnostic.location.line, diagnostic.location.column) == (35, 19)
    assert [(r.pointer, r.key) for r in diagnostic.related] == [
        ("/universes/excluded/decisions", "decision2")
    ]
    assert "inherits `decision2: c` from `excluded`" in diagnostic.message


def test_a_universe_with_no_effective_selection_has_its_own_decisions_checked(
    broken: Path, broken_report: api.ValidationReport
) -> None:
    """`unknown`, the loop and `reaches`, which only reaches it,
    have none, so `unknown`'s `decision2` isn't MISSING_DECISION; UNRESOLVED_ADDRESS is still
    checked on its own `decisions`."""
    found = effective(broken)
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


NO_SELECTION = """\
spec_version: "0.1.0"
analyses:
  subanalysis: {path: subanalysis}
  again: {path: subanalysis}
decisions:
  decision1:
    options: {a: {}, b: {}}
  decision2:
    options: {a: {}, b: {}}
outputs:
  result:
    type: metric
    format: json
    decisions: [decision1, decision2, subanalysis.decision1]
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a, decision2: a}
  unknown:
    derived_from: u9
    decisions: {subanalysis.decision1: a, again.decision1: a, decision2: z}
"""
"""A universe with no effective selection whose own keys break each rule still checked on them,
and are the only ones through `subanalysis` and `again`, two declarations of one folder."""


def test_a_universe_with_no_effective_selection_checks_and_drives_by_its_own_keys(
    tmp_path: Path,
) -> None:
    """`unknown` has no effective selection, but UNKNOWN_OPTION
    (`decision2: z`) and DUPLICATE_ELEMENT (`again.decision1` spells `subanalysis.decision1`) are
    still checked on its own `decisions`; and driving counts them, so the root's universes drive
    `subanalysis` and `again`. `u1` leaves `subanalysis`'s `decision1` unset, and
    MISSING_DECISION spells it by the first of its shortest addresses, `again.decision1`."""
    top = repository(tmp_path, {**FILES, "astra.yaml": NO_SELECTION})
    report = api.validate(top)
    assert sorted((d.code, d.location.pointer, d.location.key) for d in report.diagnostics) == [
        ("DUPLICATE_ELEMENT", "/universes/unknown/decisions", "again.decision1"),
        ("MISSING_DECISION", "/universes/u1/decisions", None),
        ("UNKNOWN_DERIVED_FROM", "/universes/unknown/derived_from", None),
        ("UNKNOWN_OPTION", "/universes/unknown/decisions/decision2", None),
    ]
    assert "selects nothing for `again.decision1`" in next(
        d.message for d in report.diagnostics if d.code == "MISSING_DECISION"
    )
    stack = bind(WorktreeReader(top, Repository(top)), "")[0]
    assert stack is not None
    driven = Context(stack, Catalogue.load()).driven
    assert {tuple(d.id for d in chain) for chain in driven[ROOT_ID]} == {
        ("subanalysis",),
        ("again",),
    }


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
"""An analysis with a universe `v1` of its own, which uses the decision it sets."""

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
    `universes` is an error, reported at its key in `stage`'s file, whether `stage` is validated
    from the top, which declares it, or as the root."""
    files = {"astra.yaml": declaring("{stage: {path: stage}}", PLAIN), "stage/astra.yaml": DECIDING}
    top = repository(tmp_path, files)
    for root in (top, top / "stage"):
        report = api.validate(root)
        assert [d.code for d in report.diagnostics] == ["UNIVERSES_IN_SUB_ANALYSIS"]
        assert in_sub_analysis(report) == [("stage/astra.yaml", "/universes", "v1", None)]
        assert report.diagnostics[0].level == "error"


def test_a_sub_analysiss_universe_at_a_commit_is_reported_at_that_commit(
    tmp_path: Path,
) -> None:
    """Analyses from a commit are judged by the rule too: the universe is reported in the
    sub-analysis's file at that commit, reached through the root's own top there, and nothing in
    the root's file."""
    files = {"astra.yaml": declaring("{study: {path: study}}", PLAIN), "study/astra.yaml": DECIDING}
    top = repository(tmp_path, files)
    first = head(top)
    root = declaring(f"{{old: {{path: ., commit: '{first}'}}}}", PLAIN)
    report = api.validate(repository(top, {"astra.yaml": root}))
    assert in_sub_analysis(report) == [("study/astra.yaml", "/universes", "v1", first)]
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
    """The analysis at the top of its repository has universes of its own, whether it is
    validated as the root or reached from a sub-analysis that declares it."""
    files = {
        "astra.yaml": declaring("{stage: {path: stage}}"),
        "stage/astra.yaml": declaring("{parent: {path: ..}}", PLAIN),
    }
    top = repository(tmp_path, files)
    for root in (top, top / "stage"):
        assert api.validate(root).diagnostics == ()


# --- Keys through declarations: DUPLICATE_ELEMENT and MISSING_DECISION ---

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
  again: {path: .}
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
"""`stage`: a sub-analysis, so it has no universes, and the root's universes set its
decisions."""

LIB = (
    """spec_version: "0.1.0"
analyses:
  deep: {path: deep}
  parent: {path: ..}
"""
    + OUTPUT % "lib_result"
)
"""An analysis with no decisions, which declares another and its parent."""

NESTED = (
    """spec_version: "0.1.0"
analyses:
  stage: {path: stage}
  stage2: {path: stage}
  inner: {path: stage/inner}
  lib: {path: lib}
  self: {path: .}
  bad: {path: bad}
decisions:
  decision1:
    options: {a: {}, b: {}}
"""
    + (OUTPUT % "result").replace(
        "    recipe:", "    decisions: [decision1, stage.d, stage.inner.d]\n    recipe:"
    )
    + """\
universes:
  u1:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a}
  u2:
    decisions: {decision1: b, stage.d: a, inner.d: b}
  u3:
    derived_from: u1
    decisions: {stage.inner.d: b}
"""
)
"""The root of `stage`, which declares `inner`, `again: {path: .}` and `parent: {path: ..}`, with
the root declaring `inner` a second time: its keys spell `stage.inner.d` and `inner.d`."""

NESTED_KEPT = {
    "astra.yaml": NESTED.replace("  bad: {path: bad}\n", ""),
    "stage/astra.yaml": STAGE,
    "stage/inner/astra.yaml": INNER,
    "lib/astra.yaml": LIB,
    "lib/deep/astra.yaml": 'spec_version: "0.1.0"\n' + OUTPUT % "deep_result",
}

NESTED_BROKEN = {
    **NESTED_KEPT,
    "astra.yaml": NESTED
    + """\
  two_keys:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, inner.d: a}
  other_key:
    derived_from: u1
    decisions: {inner.d: b}
  again:
    decisions: {decision1: a, stage2.again.d: c, stage.inner.d: a}
  parent:
    decisions: {stage.d: a, stage.inner.d: a, stage.parent.decision1: a}
  itself:
    decisions: {self.decision1: a, stage.d: a, stage.inner.d: a}
  unset:
    decisions: {decision1: b}
  through_bad:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, bad.parent.decision1: a}
  through_nothing:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, stage.nothere.parent.decision1: a}
""",
    "bad/astra.yaml": LIB + "name: not a field\n",
}


@pytest.fixture(scope="module")
def nested_report(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    return api.validate(repository(tmp_path_factory.mktemp("nested"), NESTED_BROKEN))


def test_a_decision_set_under_either_of_its_addresses_breaks_no_rule(tmp_path: Path) -> None:
    """`stage.inner.d` and `inner.d` name one decision, set under either in different
    universes; u3 changes it under the key it inherits. Each universe sets every decision of the
    root, `stage` and `inner`."""
    assert found(api.validate(repository(tmp_path, NESTED_KEPT))) == []


def test_each_rule_on_keys_through_declarations_is_broken(
    nested_report: api.ValidationReport,
) -> None:
    """Two own keys naming one decision, even selecting one option (DUPLICATE_ELEMENT), though
    an own key replaces a decision inherited under another key; and a universe that leaves the
    decisions of `stage` and `inner` unset (MISSING_DECISION). A key that loops
    (`stage2.again.d` through `again: {path: .}`, `stage.parent.decision1` back to the root, and
    `self.decision1`) still names its decision, so the excluded `stage.d: c` is
    EXCLUDED_OPTION_SELECTED, and `again`, `parent` and `itself` set every decision."""
    assert found(nested_report) == [
        ("DUPLICATE_ELEMENT", "/universes/two_keys/decisions", "inner.d"),
        ("EXCLUDED_OPTION_SELECTED", "/universes/again/decisions", "stage2.again.d"),
        ("MISSING_DECISION", "/universes/unset/decisions", None),
        ("MISSING_DECISION", "/universes/unset/decisions", None),
    ]


def test_duplicate_element_names_the_other_key(nested_report: api.ValidationReport) -> None:
    """The message says to remove one of the two keys, and the other key is a related place."""
    (two,) = [d for d in nested_report.diagnostics if d.code == "DUPLICATE_ELEMENT"]
    assert two.message == "`inner.d` and `stage.inner.d` name one decision: remove one"
    assert [(r.pointer, r.key) for r in two.related] == [
        ("/universes/two_keys/decisions", "stage.inner.d")
    ]


def test_missing_decision_names_each_decision_unset(nested_report: api.ValidationReport) -> None:
    """`unset` sets `decision1` alone. Each decision it leaves unset is named by its shortest
    address from the top, among equals the first in alphabetical order: `inner.d`, not
    `stage.inner.d`, and `stage.d`, not `stage2.d`."""
    assert [d.message for d in nested_report.diagnostics if d.code == "MISSING_DECISION"] == [
        "`unset` selects nothing for `inner.d`: select one of its options",
        "`unset` selects nothing for `stage.d`: select one of its options",
    ]


def test_nothing_through_an_undetermined_analysis_or_a_name_that_names_nothing(
    nested_report: api.ValidationReport,
) -> None:
    """`bad.parent.decision1` goes through `bad`, whose file is invalid, and
    `stage.nothere.parent.decision1` through `nothere`, which `stage` doesn't declare: no decision
    of `bad` is missing, and the second names nothing."""
    reported = {
        (d.code, d.location.key)
        for d in nested_report.diagnostics
        if d.location.pointer.startswith(("/universes/through_", "/universes/bad"))
        or d.location.file == "bad/astra.yaml"
    }
    assert reported == {
        ("UNRESOLVED_ADDRESS", "stage.nothere.parent.decision1"),
        ("UNKNOWN_FIELD", "name"),
    }


DECIDED = """spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
""" + (OUTPUT % "out").replace("    recipe:", "    decisions: [d]\n    recipe:")
"""An analysis with a decision `d`, which its `out`, built per universe, uses."""


def test_no_decision_of_an_analysis_declared_with_a_commit_is_missing(tmp_path: Path) -> None:
    """`old` is the root's own top at a commit, which declares `stage`, a sub-analysis with
    decisions `d` and `e`. The root's universe sets neither, as it sets no decision through a
    declaration with a `commit`, and `old` has no universes to set them."""
    both = DECIDED.replace("decisions:\n  d:\n", "decisions:\n  e:\n    options: {a: {}}\n  d:\n")
    both = both.replace("    decisions: [d]\n", "    decisions: [d, e]\n")
    files = {"astra.yaml": declaring("{stage: {path: stage}}", DECIDED), "stage/astra.yaml": both}
    top = repository(tmp_path / "root", files)
    root = declaring(
        f"{{old: {{path: ., commit: '{head(top)}'}}}}",
        DECIDED + "universes:\n  u1:\n    decisions: {d: a}\n",
    )
    assert api.validate(repository(top, {"astra.yaml": root})).diagnostics == ()


def test_examples_iris_pipeline_breaks_no_rule_on_selections(tmp_path: Path) -> None:
    """astra-spec's `examples/iris_pipeline`: the root's universes set every decision of both
    stages, whose `..` and sibling declarations add none; `mlp_svm` inherits the rest."""
    shutil.copytree(SPEC / "examples" / "iris_pipeline", tmp_path / "pipeline")
    assert found(api.validate(repository(tmp_path / "pipeline", {}))) == []
