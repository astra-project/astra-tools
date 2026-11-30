"""The rules on what a universe selects: `DUPLICATE_ELEMENT`, `KEY_THROUGH_COMMIT`,
`MISSING_DECISION` and `UNKNOWN_PIN_UNIVERSE`, with what isn't checked through an undetermined
analysis or a name that names nothing; and the universe each pin and import names.

The first stacks hold `stage`, a folder with `inner` below it, which declares the aliases
`again: {path: .}` and `parent: {path: ..}`; the root declares `inner: {path: stage/inner}` and
`self: {path: .}`, so that one decision has a key by its folders, `stage.inner.d`, and one by
an alias, `inner.d`: a keeping one, and a breaking one. Then come keys that leave their
repository, through a `commit`, a `url` or a gitlink, whose analysis selects its own decisions.
The last has `output5`, reading the remote `subanalysis`, with the import `subanalysis_v1`.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis import rules
from astra._internal.analysis.stack import Element, Identity, Stack, bind
from astra._internal.analysis.universes import imports, pins
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import by_url, git, head, repository
from tests.spec import SPEC
from tests.test_commits import NOWHERE, ZERO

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
"""`stage`: a sub-analysis, so it has no universes, and the root's universes select its
decisions. It reaches `inner` by its folder's name, itself as `again` and the root as
`parent`."""

ROOT = (
    """spec_version: "0.1.0"
analyses:
  inner: {path: stage/inner}
  self: {path: .}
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
    decisions: {inner.d: b}
  aliased:
    decisions: {self.decision1: a, stage.again.d: a, stage.inner.d: a}
  round:
    decisions: {stage.parent.decision1: a, stage.d: a, stage.parent.inner.d: a}
"""
)
"""A root whose universes name the three decisions `result` lists by their folders, by the
alias `inner`, and through aliases that lead back: `self`, `stage`'s `again` and its `parent`."""

KEPT_FILES = {
    "astra.yaml": ROOT,
    "stage/astra.yaml": STAGE,
    "stage/inner/astra.yaml": INNER,
}

BROKEN_FILES = {
    **KEPT_FILES,
    "astra.yaml": ROOT
    + """\
  two_keys:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, inner.d: a}
  itself_twice:
    decisions: {decision1: a, self.decision1: a, stage.d: a, stage.inner.d: a}
  excluded:
    decisions: {decision1: a, stage.again.d: c, stage.inner.d: a}
  unset:
    decisions: {decision1: b}
  through_bad:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, bad.parent.decision1: a}
  through_nothing:
    decisions: {decision1: a, stage.d: a, stage.inner.d: a, stage.nothere.parent.decision1: a}
""",
    "bad/astra.yaml": INNER.replace("decisions:", "analyses:\n  parent: {path: ..}\ndecisions:")
    + "name: not a field\n",
}

CHECKED = rules.universes.CODES | rules.selections.CODES
"""The codes of the rules on universes and on what they select."""

ROOT_ID = Identity("")


def found(report: api.ValidationReport) -> list[tuple[str, str, str, str | None]]:
    return [
        (d.code, d.location.file, d.location.pointer, d.location.key)
        for d in report.diagnostics
        if d.code in CHECKED
    ]


def bound(top: Path, folder: str = "") -> Stack:
    stack = bind(WorktreeReader(top, Repository(top)), folder)[0]
    assert stack is not None
    return stack


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("kept"), KEPT_FILES)


@pytest.fixture(scope="module")
def broken(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("broken"), BROKEN_FILES)


@pytest.fixture(scope="module")
def broken_report(broken: Path) -> api.ValidationReport:
    return api.validate(broken)


# --- One decision, under whichever key names it ---


def test_a_decision_selected_by_a_folders_name_or_an_alias_breaks_no_rule(kept: Path) -> None:
    """`stage.inner.d` and `inner.d` name one decision, set under either in different universes;
    `u3` replaces under the alias what `u1`, which it derives from, set by the folders' names;
    and a key through an alias that leads back, `self.decision1`, `stage.again.d` or
    `stage.parent.inner.d`, names its decision as any other does."""
    assert found(api.validate(kept)) == []


def test_a_derived_universe_replaces_a_decision_under_either_key(kept: Path) -> None:
    """`u3` inherits `stage.inner.d: a` from `u1` and sets `inner.d: b`: its selection of that
    one decision is `b`, and `u1`'s stays `a`."""
    analysis = api.resolve(kept)
    (root,) = [each for each in analysis.analyses if each.key == ""]
    selected = {universe.ref: universe.selection for universe in root.universes}
    assert selected["universes.u1"]["stage.inner.decisions.d"] == "a"
    assert selected["universes.u3"] == {
        "decisions.decision1": "a",
        "stage.decisions.d": "a",
        "stage.inner.decisions.d": "b",
    }


# --- the rules ---


def test_each_rule_on_selections_is_broken(broken_report: api.ValidationReport) -> None:
    """Two own keys naming one decision, by its folders and by an alias, even selecting one
    option, or by its id and through `self` (DUPLICATE_ELEMENT); and a universe that leaves unset
    two decisions it uses (MISSING_DECISION). A key through an alias still names its decision,
    so `stage.again.d: c`, an excluded option of `stage.d`, is EXCLUDED_OPTION_SELECTED, and
    `stage.d` isn't missing there."""
    assert found(broken_report) == [
        ("DUPLICATE_ELEMENT", "astra.yaml", "/universes/two_keys/decisions", "inner.d"),
        ("DUPLICATE_ELEMENT", "astra.yaml", "/universes/itself_twice/decisions", "self.decision1"),
        (
            "EXCLUDED_OPTION_SELECTED",
            "astra.yaml",
            "/universes/excluded/decisions",
            "stage.again.d",
        ),
        ("MISSING_DECISION", "astra.yaml", "/universes/unset/decisions", None),
        ("MISSING_DECISION", "astra.yaml", "/universes/unset/decisions", None),
    ]
    assert all(d.level == "error" for d in broken_report.diagnostics if d.code in CHECKED)


def test_duplicate_element_names_the_other_key(broken_report: api.ValidationReport) -> None:
    """Each decision has one key in a universe's own `decisions`, so the message names both and
    the decision by its address from the root, and the first key is a related place."""
    two, itself = [d for d in broken_report.diagnostics if d.code == "DUPLICATE_ELEMENT"]
    assert "`inner.d` and `stage.inner.d` name one decision, `stage.inner.d`" in two.message
    assert [(r.pointer, r.key) for r in two.related] == [
        ("/universes/two_keys/decisions", "stage.inner.d")
    ]
    assert "`self.decision1` and `decision1` name one decision, `decision1`" in itself.message
    assert [(r.pointer, r.key) for r in itself.related] == [
        ("/universes/itself_twice/decisions", "decision1")
    ]


def test_missing_decision_names_each_decision_unset_by_its_address_from_the_root(
    broken_report: api.ValidationReport,
) -> None:
    """`unset` uses the three decisions `result` lists, and sets one: each of the others is
    named by its folders from the root, whichever key another universe sets it under."""
    messages = [
        d.message
        for d in broken_report.diagnostics
        if d.code == "MISSING_DECISION" and d.location.file == "astra.yaml"
    ]
    assert sorted(message.split("`")[3] for message in messages) == ["stage.d", "stage.inner.d"]
    assert all(message.startswith("`unset` selects nothing for ") for message in messages)


def test_a_decision_read_through_an_alias_is_missing_under_its_address(tmp_path: Path) -> None:
    """The root reads `inner.inner_result`, by an alias, which lists `d`: `u1` uses it and leaves it
    unset, and the message names it `stage.inner.d`, its address from the root."""
    inner = INNER.replace("    recipe:", "    decisions: [d]\n    recipe:")
    root = (
        'spec_version: "0.1.0"\nanalyses:\n  inner: {path: stage/inner}\n'
        + (OUTPUT % "result").replace(
            "    recipe:", "    inputs: [inner.inner_result]\n    recipe:"
        )
        + "universes:\n  u1: {}\n"
    )
    report = api.validate(
        repository(tmp_path, {"astra.yaml": root, "stage/inner/astra.yaml": inner})
    )
    assert found(report) == [("MISSING_DECISION", "astra.yaml", "/universes/u1", None)]
    assert (
        "`u1` selects nothing for `stage.inner.d`, which it uses" in report.diagnostics[0].message
    )


def test_nothing_through_an_undetermined_analysis_or_a_name_that_names_nothing(
    broken_report: api.ValidationReport,
) -> None:
    """`bad.parent.decision1` is judged up to `bad`, whose file is invalid, and
    `stage.nothere.parent.decision1` up to `nothere`, which is neither a folder of `stage` nor
    an alias in its file: no decision of `bad` is missing; the second names nothing."""
    reported = {
        (d.code, d.location.key)
        for d in broken_report.diagnostics
        if d.location.pointer.startswith(("/universes/through_", "/universes/bad"))
        or d.location.file == "bad/astra.yaml"
    }
    assert reported == {
        ("UNRESOLVED_ADDRESS", "stage.nothere.parent.decision1"),
        ("UNKNOWN_FIELD", "name"),
    }


# --- Keys that leave their repository: KEY_THROUGH_COMMIT ---

DECIDED = """spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
""" + (OUTPUT % "out").replace("    recipe:", "    decisions: [d]\n    recipe:")
"""An analysis with a decision `d`, which its `out`, built per universe, uses."""


def declaring(analyses: str, text: str = DECIDED) -> str:
    """`text`, which declares `analyses` (a flow map)."""
    return text.replace('spec_version: "0.1.0"\n', f'spec_version: "0.1.0"\nanalyses: {analyses}\n')


def keying(analyses: str, keys: str = "", outputs: str = "") -> str:
    """A root that declares `analyses` (a flow map), with `outputs` beside its `result`, which
    lists its own `decision1`, and a `u1` that sets `keys` (flow map entries) beside it."""
    result = (OUTPUT % "result").replace("    recipe:", "    decisions: [decision1]\n    recipe:")
    selection = ", ".join(filter(None, ("decision1: a", keys)))
    return declaring(
        analyses,
        'spec_version: "0.1.0"\ndecisions:\n  decision1:\n    options: {a: {}, b: {}}\n'
        + result
        + outputs
        + f"universes:\n  u1:\n    decisions: {{{selection}}}\n",
    )


def keyed(report: api.ValidationReport) -> list[tuple[str, str, str | None, str | None]]:
    """Each KEY_THROUGH_COMMIT, as its file, its pointer, its key and its commit."""
    return [
        (d.location.file, d.location.pointer, d.location.key, d.location.commit)
        for d in report.diagnostics
        if d.code == "KEY_THROUGH_COMMIT"
    ]


@pytest.fixture
def library(tmp_path: Path) -> Path:
    """A repository whose top and `stage` each hold `DECIDED`."""
    return repository(tmp_path / "library", {"astra.yaml": DECIDED, "stage/astra.yaml": DECIDED})


@pytest.mark.parametrize(
    ("analyses", "key", "through", "why"),
    [
        (  # case 132
            "{remote: {url: '<url>', commit: '<remote>'}}",
            "remote.d",
            "remote",
            "declared by `url` and `commit`",
        ),
        (  # its own folder at an earlier commit: another revision of the repository
            "{previous: {path: ., commit: '<first>'}}",
            "previous.d",
            "previous",
            "declared with a `commit`",
        ),
        (  # case 134: into a sub-analysis by its folder's name, then its remote
            "{}",
            "stage.remote.d",
            "stage.remote",
            "declared by `url` and `commit`",
        ),
        (  # case 133: a folder of a commit by its name, after the alias that leaves the tree
            "{previous: {path: ., commit: '<first>'}}",
            "previous.stage.d",
            "previous",
            "declared with a `commit`",
        ),
        (  # a sub-analysis of an earlier commit, then its parent there
            "{previous: {path: ., commit: '<first>'}}",
            "previous.stage.parent.d",
            "previous",
            "declared with a `commit`",
        ),
        (  # an unreachable remote: the key still goes through it
            f"{{remote: {{url: '{NOWHERE}', commit: '{ZERO}'}}}}",
            "remote.d",
            "remote",
            "declared by `url` and `commit`",
        ),
    ],
    ids=[
        "url",
        "self-commit",
        "to-remote",
        "folder-at-a-commit",
        "to-parent",
        "unreachable",
    ],
)
def test_a_key_through_a_declaration_with_a_commit_breaks_key_through_commit(
    tmp_path: Path, library: Path, analyses: str, key: str, through: str, why: str
) -> None:
    """Reported at the key, naming its ids up to the first that leaves the working tree, whose
    repository selects its own decisions there, whether or not it can be got. Nothing here uses
    the decision, yet no UNUSED_DECISION follows: the key breaks this one rule. `u1` sets
    `stage.d` too, which the working tree's own `stage.out` uses."""
    url, remote = library.as_uri(), head(library)
    stage = declaring(f"{{parent: {{path: ..}}, remote: {{url: '{url}', commit: '{remote}'}}}}")
    top = repository(tmp_path / "root", {"astra.yaml": DECIDED, "stage/astra.yaml": stage})
    text = analyses.replace("<url>", url).replace("<remote>", remote).replace("<first>", head(top))
    root = keying(text, f"stage.d: a, {key}: a")
    report = api.validate(repository(top, {"astra.yaml": root}))
    assert keyed(report) == [("astra.yaml", "/universes/u1/decisions", key, None)]
    (diagnostic,) = [d for d in report.diagnostics if d.code == "KEY_THROUGH_COMMIT"]
    assert diagnostic.level == "error"
    assert (
        f"`{key}` goes through `{through}`, {why}: a repository read at a commit selects its own "
        "decisions. Remove the key" in diagnostic.message
    )
    others = {d.code for d in report.diagnostics} - {"KEY_THROUGH_COMMIT", "REMOTE_UNREACHABLE"}
    assert others == set(), [d.message for d in report.diagnostics]


def test_a_key_through_a_sub_analysis_declared_at_a_commit_breaks_both_rules(
    tmp_path: Path,
) -> None:
    """Case 156: a `path` with a `commit` names the top of a repository, so `old`, the folder
    `stage` at a commit, breaks COMMIT_OF_SUB_ANALYSIS at its `path`; and a key through it
    crosses an explicit commit all the same."""
    top = repository(tmp_path / "root", {"astra.yaml": DECIDED, "stage/astra.yaml": DECIDED})
    root = keying(f"{{old: {{path: stage, commit: '{head(top)}'}}}}", "stage.d: a, old.d: a")
    report = api.validate(repository(top, {"astra.yaml": root}))
    assert [(d.code, d.location.pointer, d.location.key) for d in report.diagnostics] == [
        ("COMMIT_OF_SUB_ANALYSIS", "/analyses/old/path", None),
        ("KEY_THROUGH_COMMIT", "/universes/u1/decisions", "old.d"),
    ], [d.message for d in report.diagnostics]


def test_a_key_through_a_gitlink_breaks_key_through_commit(tmp_path: Path) -> None:
    """Case 137: a submodule is read at the commit its gitlink records in HEAD, by its folder's
    name or through an alias whose `path` crosses the gitlink, and selects its own decisions
    there as a declaration with a `commit` does."""
    library = repository(tmp_path / "library", {"astra.yaml": DECIDED, "inner/astra.yaml": DECIDED})
    top = repository(tmp_path / "root", {"astra.yaml": 'spec_version: "0.1.0"\n'})
    git(top, "submodule", "add", "--quiet", library.as_uri(), "lib")
    root = keying("{inner: {path: lib/inner}}", "lib.d: a, inner.d: a")
    report = api.validate(repository(top, {"astra.yaml": root}))
    assert keyed(report) == [
        ("astra.yaml", "/universes/u1/decisions", "lib.d", None),
        ("astra.yaml", "/universes/u1/decisions", "inner.d", None),
    ]
    for diagnostic in report.diagnostics:
        assert "a submodule, read at the commit its gitlink records" in diagnostic.message
    assert {d.code for d in report.diagnostics} == {"KEY_THROUGH_COMMIT"}


def test_nothing_of_a_repository_read_at_a_commit_is_missing_from_a_universe_here(
    tmp_path: Path,
) -> None:
    """The root reads `previous.stage.out` unpinned, which uses `d` and `e` at its commit, and
    keys `d` through the declaration: the key breaks KEY_THROUGH_COMMIT and the read
    NOT_BUILT_IN_UNIVERSE, and neither decision is missing from `u1`, which uses only decisions
    of its own repository and revision, so that no advice to set `e` contradicts them. The
    working tree's own `stage` has no decision by then."""
    both = DECIDED.replace("decisions:\n  d:\n", "decisions:\n  e:\n    options: {a: {}}\n  d:\n")
    both = both.replace("    decisions: [d]\n", "    decisions: [d, e]\n")
    top = repository(tmp_path / "root", {"astra.yaml": DECIDED, "stage/astra.yaml": both})
    root = keying(f"{{previous: {{path: ., commit: '{head(top)}'}}}}", "previous.stage.d: a")
    root = root.replace("    decisions: [", "    inputs: [previous.stage.out]\n    decisions: [", 1)
    files = {"astra.yaml": root, "stage/astra.yaml": 'spec_version: "0.1.0"\n' + OUTPUT % "out"}
    report = api.validate(repository(top, files))
    assert sorted(d.code for d in report.diagnostics) == [
        "KEY_THROUGH_COMMIT",
        "NOT_BUILT_IN_UNIVERSE",
    ], [d.message for d in report.diagnostics]


def test_a_key_through_a_commit_in_a_universe_with_no_effective_selection_is_reported(
    tmp_path: Path,
) -> None:
    """`unknown` derives from no universe, so it has no effective selection, but its own keys
    are still checked by KEY_THROUGH_COMMIT."""
    top = repository(tmp_path / "root", {"astra.yaml": DECIDED})
    root = keying(f"{{previous: {{path: ., commit: '{head(top)}'}}}}")
    root += "  unknown:\n    derived_from: nowhere\n    decisions: {previous.d: a}\n"
    report = api.validate(repository(top, {"astra.yaml": root}))
    assert keyed(report) == [("astra.yaml", "/universes/unknown/decisions", "previous.d", None)]


def test_a_remotes_universe_keying_through_a_commit_is_reported_in_its_file(
    tmp_path: Path,
) -> None:
    """In a remote, the remote's own `u1` keys through `previous`, its own folder at an earlier
    commit. It is reported in the remote's file at its commit, and the root's declaration of the
    remote breaks DECLARED_ANALYSIS_INVALID."""
    remote = repository(tmp_path / "remote", {"astra.yaml": DECIDED})
    analyses = f"{{previous: {{path: ., commit: '{head(remote)}'}}}}"
    repository(remote, {"astra.yaml": keying(analyses, "previous.d: a")})
    at = head(remote)
    root = declaring(f"{{remote: {{url: '{remote.as_uri()}', commit: '{at}'}}}}")
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": root}))
    assert keyed(report) == [("astra.yaml", "/universes/u1/decisions", "previous.d", at)]
    assert [d.code for d in report.diagnostics if d.location.commit is None] == [
        "DECLARED_ANALYSIS_INVALID"
    ]


def test_a_snapshots_universe_selects_the_decisions_of_its_own_folders(tmp_path: Path) -> None:
    """Case 136: a key stays in its repository and revision where the universe is the
    snapshot's own. The remote's `v1` sets `stage.d`, of a folder of its own tree, and the root
    reads `remote.stage.out` pinned to it."""
    files = {
        "astra.yaml": 'spec_version: "0.1.0"\n'
        + (OUTPUT % "top").replace("    recipe:", "    inputs: [stage.out]\n    recipe:")
        + "universes:\n  v1:\n    decisions: {stage.d: a}\n",
        "stage/astra.yaml": DECIDED,
    }
    remote = by_url(tmp_path / "remote", files)
    root = f'spec_version: "0.1.0"\nanalyses:\n  remote: {remote}\n' + (OUTPUT % "result").replace(
        "    recipe:", "    inputs: [remote.stage.out#v1]\n    recipe:"
    )
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": root}))
    assert (report.diagnostics, report.valid) == ((), True)


SWITCHING = """\
  chosen:
    switch: decision1
    cases: {a: remote.out#va, b: remote.out#vb}
  reads:
    type: metric
    format: json
    inputs: [chosen]
    recipe:
      command: python make.py '{inputs.chosen}' '{output}'
"""
"""A switch over a remote's `out`, pinned to each of two of the remote's own universes."""


def test_a_switch_over_a_remotes_pinned_results_keeps_key_through_commit(tmp_path: Path) -> None:
    """Case 135: a switch's cases read a remote's output pinned to two of its own universes, so
    each universe of the root reads one of them, and none selects anything of the remote."""
    universes = "universes:\n  va: {decisions: {d: a}}\n  vb: {decisions: {d: b}}\n"
    remote = by_url(tmp_path / "remote", {"astra.yaml": DECIDED + universes})
    root = keying(f"{{remote: {remote}}}", "", SWITCHING)
    root += "  u2:\n    decisions: {decision1: b}\n"
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": root}))
    assert (report.diagnostics, report.valid) == ((), True)


# --- Pins and imported universes ---

SUBANALYSIS = """\
spec_version: "0.1.0"
analyses:
  inner: <inner>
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
  v1:
    decisions: {decision1: b}
  inner_w1: {analysis: inner, universe: w1}
"""
"""`subanalysis`, the top of a repository of its own, with universes `u1` and `v1` of its own and
an import of its `inner`'s `w1`."""

SUBANALYSIS_INNER = """\
spec_version: "0.1.0"
decisions:
  e:
    options: {a: {}, b: {}}
outputs:
  output2:
    type: metric
    format: json
    decisions: [e]
    recipe:
      command: python make.py '{decisions.e}' '{output}'
universes:
  w1:
    decisions: {e: a}
"""
"""`subanalysis`'s `inner`, the top of another, with a universe `w1` of its own."""

PINNING = """\
spec_version: "0.1.0"
analyses:
  subanalysis: <subanalysis>
  again: <subanalysis>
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
  output5:
    type: table
    format: csv
    inputs:
      - subanalysis.output1#u1               # the root's u1, which isn't subanalysis's
      - subanalysis.output1#subanalysis_u1   # subanalysis's own u1, imported
      - subanalysis.output1#v1               # subanalysis's own v1
      - subanalysis.output1#subanalysis_v1   # the import of subanalysis's v1
      - output1#u2
      - input1#u1
    recipe:
      command: python make.py '{output}'
  output6:
    type: table
    format: csv
    inputs:
      - subanalysis.output1#v9
      - output1#v1
      - input1#v1
      - subanalysis.output1#inner_w1
      - nothere.output1#v9
      - output1#nothing_v9
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}
  subanalysis_u1:                            # an import of subanalysis's u1
    analysis: subanalysis
    universe: u1
  subanalysis_v1:                  # an import of subanalysis's own universe v1
    analysis: subanalysis
    universe: v1
  again_u1: {analysis: again, universe: u1}
  nothing_v9: {analysis: subanalysis, universe: v9}
findings:
  insight1:
    claim: The two universes differ.
    evidence: [{artifact: "output1#u9"}, {artifact: "subanalysis.output1#v1"}]
"""
"""`output5`, and in `output6` a pin for each way to name no universe."""

PINNING_STAGE = 'spec_version: "0.1.0"\nanalyses:\n  top: {path: ..}\n' + (
    OUTPUT % "staged"
).replace(
    "    recipe:",
    "    inputs:\n"
    "      - top.output1#u2\n"
    "      - top.subanalysis.output1#subanalysis_v1\n"
    "      - top.subanalysis.output1#v1\n"
    "    recipe:",
)
"""A sub-analysis of the root, which has no universes: its pins name those of the root."""


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The root, in a folder beside `subanalysis` and `inner`, each a remote, with a
    sub-analysis `stage` nothing of the root reads."""
    top = tmp_path_factory.mktemp("pinning")
    inner = by_url(top / "inner", {"astra.yaml": SUBANALYSIS_INNER})
    files = {"astra.yaml": SUBANALYSIS.replace("<inner>", inner), "data/input1.csv": "2\n"}
    subanalysis = by_url(top / "subanalysis", files)
    files = {
        "astra.yaml": PINNING.replace("<subanalysis>", subanalysis),
        "data/input1.csv": "1\n",
        "stage/astra.yaml": PINNING_STAGE,
    }
    return repository(top / "root", files)


def test_a_pin_names_the_roots_entry_or_the_producers_universe(pinning: Path) -> None:
    """`#u1` names the root's own `u1`, `#subanalysis_u1` the universe the import names, and
    `#v1`, since the root has no `v1`, the `v1` of the root of the repository that supplies
    `subanalysis.output1`, as the import `subanalysis_v1` does; a pin on an input names a
    universe too."""
    stack = bound(pinning)
    named = {
        r.pointer: pinned
        for r, pinned in pins(stack, imports(stack)).items()
        if r.file == ROOT_ID and r.pointer[:2] == ("outputs", "output5")
    }
    subanalysis = Identity("", head(pinning.parent / "subanalysis"))
    assert named == {
        ("outputs", "output5", "inputs", 0): Element(ROOT_ID, "universe", "u1"),
        ("outputs", "output5", "inputs", 1): Element(subanalysis, "universe", "u1"),
        ("outputs", "output5", "inputs", 2): Element(subanalysis, "universe", "v1"),
        ("outputs", "output5", "inputs", 3): Element(subanalysis, "universe", "v1"),
        ("outputs", "output5", "inputs", 4): Element(ROOT_ID, "universe", "u2"),
        ("outputs", "output5", "inputs", 5): Element(ROOT_ID, "universe", "u1"),
    }


def test_a_sub_analysiss_pin_names_a_universe_of_its_repositorys_root(pinning: Path) -> None:
    """Case 118: `stage` has no universes, so its pins are looked up at the root of its
    repository: `#u2` is the root's universe, `#subanalysis_v1` the root's import, and `#v1`,
    which the root has no entry for, the producer's own."""
    stack = bound(pinning, "stage")
    named = {
        r.pointer[-1]: pinned
        for r, pinned in pins(stack, imports(stack)).items()
        if r.file == Identity("stage")
    }
    subanalysis = Identity("", head(pinning.parent / "subanalysis"))
    assert named == {
        0: Element(ROOT_ID, "universe", "u2"),
        1: Element(subanalysis, "universe", "v1"),
        2: Element(subanalysis, "universe", "v1"),
    }
    codes = {
        d.code for d in api.validate(pinning / "stage").diagnostics if "stage" in d.location.file
    }
    assert codes == set()


def test_imports_of_one_universe_name_that_one_universe(pinning: Path) -> None:
    """An import resolves at the root that writes it, under any id and through any alias; one
    at the root of a repository read at a commit can name the universe of a repository it
    declares in turn."""
    found = imports(bound(pinning))
    subanalysis = Identity("", head(pinning.parent / "subanalysis"))
    subanalysis_u1 = Element(subanalysis, "universe", "u1")
    assert found[ROOT_ID, "subanalysis_u1"] == found[ROOT_ID, "again_u1"] == subanalysis_u1
    assert found[ROOT_ID, "subanalysis_v1"] == Element(subanalysis, "universe", "v1")
    assert found[ROOT_ID, "nothing_v9"] is None
    inner_w1 = Element(Identity("", head(pinning.parent / "inner")), "universe", "w1")
    assert found[subanalysis, "inner_w1"] == inner_w1


def test_a_pin_that_names_no_universe_breaks_unknown_pin_universe(pinning: Path) -> None:
    """Neither the root of the file's repository nor that of the element's has the universe, as
    for an element of the file's own repository; an import at the other root isn't one of its
    universes; and evidence pins as `Output.inputs` does. A reference that names nothing isn't
    checked, nor a pin naming the root's entry, an import that names nothing."""
    report = api.validate(pinning)
    pinned = [
        (d.location.pointer, d.level)
        for d in report.diagnostics
        if d.code == "UNKNOWN_PIN_UNIVERSE"
    ]
    assert pinned == [
        ("/outputs/output6/inputs/0", "error"),
        ("/outputs/output6/inputs/1", "error"),
        ("/outputs/output6/inputs/2", "error"),
        ("/outputs/output6/inputs/3", "error"),
        ("/findings/insight1/evidence/0/artifact", "error"),
    ]
    messages = [d.message for d in report.diagnostics if d.code == "UNKNOWN_PIN_UNIVERSE"]
    assert "the root of this repository has no entry `v9` in its `universes`" in messages[0]
    assert "nor has the root of `subanalysis`'s repository a universe `v9`" in messages[0]
    assert "is an import at the root of `subanalysis`'s repository" in messages[3]


def test_examples_iris_pipeline_selects_as_written(tmp_path: Path) -> None:
    """astra-spec's `examples/iris_pipeline`: the root's universes select both stages'
    decisions by their folders' names, each stage reads the root through its `iris` alias, and
    `mlp_svm` inherits what it doesn't set."""
    shutil.copytree(SPEC / "examples" / "iris_pipeline", tmp_path / "pipeline")
    top = repository(tmp_path / "pipeline", {})
    assert found(api.validate(top)) == []
    members = sorted(str(identity) for identity in bound(top).analyses)
    assert members == [".", "classification", "feature_extraction"]
