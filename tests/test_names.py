"""Names: `UNRESOLVED_ADDRESS`, in every field its rows list (Rules), a switch's `switch` and
cases too, and in an `artifact` that names a switch with a case on an input; and where it isn't
checked: through an undetermined analysis, under a name that names nothing, or on a cycle.

The breaking cases share one stack, whose every address names nothing but the switch an
`artifact` cites; the keeping ones another, whose every address resolves, by a folder's name
and by an alias, `self: {path: .}` and `..` too."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from tests.conftest import by_url, repository

SUB = """\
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
    inputs: [input1, parent.%s]
    decisions: [decision1]
    recipe:
      command: python make.py '{output}'
"""
"""The sub-analysis `sub`, with an output reading one of its parent's through `..`."""

BASE = """\
spec_version: "0.1.0"
universes:
  w1: {}
"""
"""A repository of its own, with a universe."""

UP = """\
spec_version: "0.1.0"
analyses:
  base: %s
outputs:
  output1:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
universes:
  v1: {}
  up_w1: {analysis: base, universe: w1}
"""
"""Another repository, declared by its URL: a universe `v1` of its own, and an import."""


def upstream(folder: Path) -> str:
    """`UP`, in a repository of its own that declares `BASE`'s, as a declaration by `url`."""
    return by_url(folder / "up", {"astra.yaml": UP % by_url(folder / "base", {"astra.yaml": BASE})})


BROKEN = """\
spec_version: "0.1.0"
analyses:
  up: %s
  self: {path: .}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options:
      a:
        requires: [decision9.a]
        incompatible_with: [sub.nothere.decision1.a]
      b: {}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input9, sub.output9, nothere.output1, sub.decision1#u1, group.output1]
    decisions: [decision9, sub.output1]
    recipe:
      command: python make.py '{output}'
  switch9:
    switch: nothere
    cases: {a: nothing}
  gate:
    switch: decision1
    cases: {a: output1, b: on_input}
  on_input:
    switch: decision1
    cases: {a: output1, b: input1}
universes:
  u1:
    decisions: {decision1: a, decision9: a, sub.decision9: a}
  u2:
    derived_from: u1
    decisions: {decision1: b}
  imp1: {analysis: nothere, universe: v1}
  imp2: {analysis: up, universe: v9}
  imp3: {analysis: up, universe: up_w1}
  imp4: {analysis: self, universe: u1}
  imp5: {analysis: sub, universe: v1}
findings:
  insight1:
    claim: The input isn't an output.
    evidence: [{artifact: input1}, {artifact: gate}]
"""

KEPT = """\
spec_version: "0.1.0"
analyses:
  up: %s
  again: {path: ./sub/}
  self: {path: .}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options:
      a:
        requires: [again.decision1.a]
        incompatible_with: [self.decision1.b]
      b: {}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, sub.output1#u1, again.output1, sub.parent.input1, self.output2]
    decisions: [decision1, sub.decision1, sub.parent.decision1]
    recipe:
      command: python make.py '{output}'
  output2:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a, sub.decision1: a}
  up_v1: {analysis: up, universe: v1}
  again_v1: {analysis: again.parent.up, universe: v1}
findings:
  insight1:
    claim: Both spellings name one output.
    evidence: [{artifact: "sub.output1#u1"}, {artifact: again.output1}, {artifact: self.output2}]
"""


def unresolved(report: api.ValidationReport) -> list[tuple[str, str, str | None]]:
    return [
        (d.location.file, d.location.pointer, d.location.key)
        for d in report.diagnostics
        if d.code == "UNRESOLVED_ADDRESS"
    ]


@pytest.fixture(scope="module")
def broken(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    """`sub` is reached by its folder's name, `group/` holds an analysis below it and none of
    its own, and `up` is another repository."""
    folder = tmp_path_factory.mktemp("broken")
    files = {
        "astra.yaml": BROKEN % upstream(folder),
        "sub/astra.yaml": SUB % "output9",
        "group/inner/astra.yaml": SUB % "input1",
    }
    return api.validate(repository(folder / "top", files))


def test_every_address_field_breaks_it(broken: api.ValidationReport) -> None:
    """An address that doesn't resolve to an element of its field's kind, in each field the
    rule's rows list; each written address is reported once, not again in the universe that
    inherits it."""
    assert unresolved(broken) == [
        ("astra.yaml", "/decisions/decision1/options/a/requires/0", None),
        ("astra.yaml", "/decisions/decision1/options/a/incompatible_with/0", None),
        ("astra.yaml", "/outputs/output1/inputs/0", None),
        ("astra.yaml", "/outputs/output1/inputs/1", None),
        ("astra.yaml", "/outputs/output1/inputs/2", None),
        ("astra.yaml", "/outputs/output1/inputs/3", None),
        ("astra.yaml", "/outputs/output1/inputs/4", None),
        ("astra.yaml", "/outputs/output1/decisions/0", None),
        ("astra.yaml", "/outputs/output1/decisions/1", None),
        ("astra.yaml", "/outputs/switch9/switch", None),
        ("astra.yaml", "/outputs/switch9/cases/a", None),
        ("astra.yaml", "/universes/u1/decisions", "decision9"),
        ("astra.yaml", "/universes/u1/decisions", "sub.decision9"),
        ("astra.yaml", "/universes/imp1/analysis", None),
        ("astra.yaml", "/universes/imp2/universe", None),
        ("astra.yaml", "/universes/imp3/universe", None),
        ("astra.yaml", "/universes/imp4/analysis", None),
        ("astra.yaml", "/universes/imp5/analysis", None),
        ("astra.yaml", "/findings/insight1/evidence/0/artifact", None),
        ("astra.yaml", "/findings/insight1/evidence/1/artifact", None),
        ("sub/astra.yaml", "/outputs/output1/inputs/1", None),
    ]


def test_it_is_reported_where_it_is_written(broken: api.ValidationReport) -> None:
    """At the value, or for a key of Universe.decisions at its map, naming the key."""
    found = {
        (d.location.pointer, d.location.key): d
        for d in broken.diagnostics
        if d.code == "UNRESOLVED_ADDRESS" and d.location.file == "astra.yaml"
    }
    entry = found["/outputs/output1/inputs/1", None]
    assert (entry.level, entry.location.line, entry.location.column) == ("error", 18, 22)
    assert "`sub` has no input or output `output9`" in entry.message
    key = found["/universes/u1/decisions", "sub.decision9"]
    assert (key.location.line, key.location.column) == (33, 45)
    nowhere = found["/outputs/output1/inputs/2", None].message
    assert "this analysis's folder has no folder `nothere`" in nowhere
    assert "declares no alias of that name" in nowhere
    grouping = found["/outputs/output1/inputs/4", None].message
    assert "the folder of `group` holds no astra.yaml file" in grouping


def test_a_switch_names_a_decision_and_its_cases_an_input_or_output(
    broken: api.ValidationReport,
) -> None:
    """Rules `UNRESOLVED_ADDRESS`: a `switch` names a decision, and a case an input or an output,
    a switch being an output (Elements *switch*); an `artifact` names a switch only where each of
    its cases names an output or a switch like it, nested switches included, reported at the
    `artifact` with the case on an input as related."""
    found = {d.location.pointer: d for d in broken.diagnostics if d.code == "UNRESOLVED_ADDRESS"}
    assert "this analysis has no decision `nothere`" in found["/outputs/switch9/switch"].message
    case = found["/outputs/switch9/cases/a"].message
    assert "this analysis has no input or output `nothing`" in case
    artifact = found["/findings/insight1/evidence/1/artifact"]
    assert "`on_input`'s case for `b`, `input1`, names an input" in artifact.message
    assert [r.pointer for r in artifact.related] == ["/outputs/on_input/cases/b"]


def test_an_import_names_another_repositorys_universe(broken: api.ValidationReport) -> None:
    """Never an import in that repository's root, nor a universe of the importing repository
    itself, nor anything of a sub-analysis, which has no universes."""
    found = {d.location.pointer: d.message for d in broken.diagnostics}
    assert "`up` has no universe `up_w1`" in found["/universes/imp3/universe"]
    assert "`self` is of this one" in found["/universes/imp4/analysis"]
    assert "`sub` is a sub-analysis" in found["/universes/imp5/analysis"]


SWITCHES = """\
  switch1:
    switch: sub.decision1
    cases: {a: sub.output1#u1, b: again.output1}
  switch2:
    switch: self.decision1
    cases: {a: switch1, b: self.output2}
  on_inputs:
    switch: decision1
    cases: {a: input1, b: sub.parent.input1}
"""
"""Switches whose `switch` and cases resolve by a folder's name and by aliases: `switch2` nests
`switch1`, and every case of either names an output; `on_inputs`'s cases name inputs."""


def test_every_field_keeps_it_where_its_address_resolves(tmp_path: Path) -> None:
    """By the folder `sub`'s name and the alias `again` for it, `self: {path: .}`, and `sub`'s
    `..` back to the root; and an import whose `analysis` leads through the parent to the root
    of another repository. A switch's `switch` and cases too, and an `artifact` that names a
    switch each of whose cases names an output or a switch like it (Elements *switch*, Rules
    `UNRESOLVED_ADDRESS`)."""
    text = (KEPT % upstream(tmp_path)).replace("universes:\n", SWITCHES + "universes:\n", 1)
    text = text.replace(
        "{artifact: self.output2}]", "{artifact: self.output2}, {artifact: switch2}]"
    )
    files = {"astra.yaml": text, "sub/astra.yaml": SUB % "output1"}
    assert unresolved(api.validate(repository(tmp_path / "top", files))) == []


AMBIGUOUS = """\
spec_version: "0.1.0"
inputs:
  shared: {path: data/shared.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [shared]
    recipe:
      command: python make.py '{output}'
  switch1:
    switch: decision1
    cases: {a: shared, b: output1}
  shared:
    switch: decision1
    cases: {a: output1}
"""


def test_an_id_an_input_and_a_switch_share_breaks_only_ambiguous_id(tmp_path: Path) -> None:
    """An entry of `inputs`, or a case, whose id is both an input and a
    switch names nothing, as one an input and an output share, and breaks `AMBIGUOUS_ID`, not
    this rule."""
    report = api.validate(repository(tmp_path, {"astra.yaml": AMBIGUOUS}))
    assert unresolved(report) == []
    assert "AMBIGUOUS_ID" in {d.code for d in report.diagnostics}


CYCLING = """\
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
    recipe:
      command: python make.py '{output}'
  switch1:
    switch: decision1
    cases: {a: switch2, b: input1}
  switch2:
    switch: decision1
    cases: {a: switch1, b: output1}
  switch3:
    switch: decision1
    cases: {a: output9, b: input1}
findings:
  insight1:
    claim: The cycle's cause is reported, not this.
    evidence: [{artifact: switch1}, {artifact: switch3}]
"""


def test_an_artifact_on_a_switch_whose_case_names_nothing_or_cycles_isnt_judged(
    tmp_path: Path,
) -> None:
    """A switch with a case that names nothing, or on a cycle, isn't
    judged as an `artifact`, though another case names an input: the case's own cause is
    reported."""
    report = api.validate(repository(tmp_path, {"astra.yaml": CYCLING}))
    assert unresolved(report) == [("astra.yaml", "/outputs/switch3/cases/a", None)]


@pytest.mark.parametrize(
    ("analyses", "codes"),
    [
        ("{sub: {path: nothere}}", ["MISSING_DECLARED_ANALYSIS"]),
        ("{sub: {path: ..}}", ["DECLARATION_OUTSIDE_REPOSITORY"]),
        ("{sub: {path: bad}}", ["UNKNOWN_FIELD"]),
        (
            f"{{sub: {{url: 'file:///nowhere/r.git', commit: '{'0' * 40}'}}}}",
            ["REMOTE_UNREACHABLE", "KEY_THROUGH_COMMIT"],
        ),
    ],
)
def test_no_address_through_an_undetermined_analysis_is_checked(
    tmp_path: Path, analyses: str, codes: list[str]
) -> None:
    """In the files that declare an undetermined analysis, no address through that alias is
    checked; the declaration's own code is reported, and the rules on what kind of declaration
    it is still apply: the key `sub.decision1` through a `url` breaks KEY_THROUGH_COMMIT. The
    folder `bad`, whose file is invalid, is there only where the alias leads to it."""
    text = (
        KEPT.replace(
            "analyses:\n  up: %s\n  again: {path: ./sub/}\n  self: {path: .}\n",
            f"analyses: {analyses}\n",
        )
        .replace("again.parent.up", "sub")
        .replace("analysis: up", "analysis: sub")
        .replace("again.", "sub.")
        .replace("self.", "")
    )
    files = {"astra.yaml": text, "data/input1.csv": "1\n"}
    if "bad" in analyses:
        files["bad/astra.yaml"] = SUB % "output1" + "name: x\n"
    report = api.validate(repository(tmp_path, files))
    assert unresolved(report) == []
    assert [d.code for d in report.diagnostics] == codes
