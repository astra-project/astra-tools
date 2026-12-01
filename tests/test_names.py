"""Names: `UNRESOLVED_ADDRESS`, in every field its rows list (Rules), a switch's `decision`
and cases too, in an `artifact` that names a switch, and through a declaration with a `commit`;
and where it isn't checked: through an undetermined analysis.

The breaking cases share one stack, where each field has addresses that name nothing; the keeping
ones another, whose every address resolves, through spellings, `self: {path: .}` and `..` too.
Then come the addresses through a remote."""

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
universes:
  v1:
    decisions: {decision1: a}
"""
"""The declared analysis `sub`, with a universe `v1` of its own, and an output reading one of its
parent's through `..`."""

BROKEN = """\
spec_version: "0.1.0"
analyses:
  sub: {path: sub}
  self: {path: .}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options:
      a: {}
      b: {}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input9, sub.output9, nothere.output1, sub.decision1#v1]
    decisions: [decision9, sub.output1]
    recipe:
      command: python make.py '{output}'
switches:
  switch9:
    decision: nothere
    cases: {a: nothing}
  gate:
    decision: decision1
    cases: {a: output1, b: input1}
universes:
  u1:
    decisions: {decision1: a, decision9: a, sub.decision9: a}
  u2:
    derived_from: u1
    decisions: {decision1: b}
findings:
  insight1:
    claim: The input isn't an output.
    evidence: [{artifact: input1}, {artifact: gate}]
"""

KEPT = """\
spec_version: "0.1.0"
analyses:
  sub: {path: sub}
  again: {path: ./sub/}
  self: {path: .}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options:
      a: {}
      b: {}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, sub.output1#v1, again.output1, sub.parent.input1, self.output2]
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
findings:
  insight1:
    claim: Both spellings name one output.
    evidence: [{artifact: "sub.output1#v1"}, {artifact: again.output1}, {artifact: self.output2}]
"""


def unresolved(report: api.ValidationReport) -> list[tuple[str, str, str | None]]:
    return [
        (d.location.file, d.location.pointer, d.location.key)
        for d in report.diagnostics
        if d.code == "UNRESOLVED_ADDRESS"
    ]


@pytest.fixture(scope="module")
def broken(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    files = {"astra.yaml": BROKEN, "sub/astra.yaml": SUB % "output9"}
    return api.validate(repository(tmp_path_factory.mktemp("broken"), files))


def test_every_address_field_breaks_it(broken: api.ValidationReport) -> None:
    """An address that doesn't resolve to an element of its field's kind, in each field the
    rule's rows list; each written address is reported once, not again in the universe that
    inherits it."""
    assert unresolved(broken) == [
        ("astra.yaml", "/outputs/output1/inputs/0", None),
        ("astra.yaml", "/outputs/output1/inputs/1", None),
        ("astra.yaml", "/outputs/output1/inputs/2", None),
        ("astra.yaml", "/outputs/output1/inputs/3", None),
        ("astra.yaml", "/outputs/output1/decisions/0", None),
        ("astra.yaml", "/outputs/output1/decisions/1", None),
        ("astra.yaml", "/switches/switch9/decision", None),
        ("astra.yaml", "/switches/switch9/cases/a", None),
        ("astra.yaml", "/universes/u1/decisions", "decision9"),
        ("astra.yaml", "/universes/u1/decisions", "sub.decision9"),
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
    assert (entry.level, entry.location.line, entry.location.column) == ("error", 16, 22)
    assert "`sub` has no input or output `output9`" in entry.message
    key = found["/universes/u1/decisions", "sub.decision9"]
    assert (key.location.line, key.location.column) == (29, 45)
    assert (
        "this file declares no analysis `nothere`"
        in found["/outputs/output1/inputs/2", None].message
    )


def test_a_switch_names_a_decision_and_its_cases_an_input_or_output(
    broken: api.ValidationReport,
) -> None:
    """Rules `UNRESOLVED_ADDRESS`: a switch's `decision` names a decision, and a case an input or
    an output, a switch being an output (Elements *switch*); an `artifact` names an output, never
    a switch."""
    found = {d.location.pointer: d for d in broken.diagnostics if d.code == "UNRESOLVED_ADDRESS"}
    assert "this analysis has no decision `nothere`" in found["/switches/switch9/decision"].message
    case = found["/switches/switch9/cases/a"].message
    assert "this analysis has no input or output `nothing`" in case
    artifact = found["/findings/insight1/evidence/1/artifact"].message
    assert artifact == "`gate` is a switch: cite an output"


SWITCHES = """\
switches:
  switch1:
    decision: sub.decision1
    cases: {a: sub.output1#v1, b: again.output1}
  switch2:
    decision: self.decision1
    cases: {a: switch1, b: self.output2}
  on_inputs:
    decision: decision1
    cases: {a: input1, b: sub.parent.input1}
"""
"""Switches whose `decision` and cases resolve through spellings: `switch2` nests `switch1`, and
`on_inputs`'s cases name inputs."""


def test_every_field_keeps_it_where_its_address_resolves(tmp_path: Path) -> None:
    """Through two spellings of `sub`, `self: {path: .}`, and `sub`'s `..` back to the root. A
    switch's `decision` and cases too (Elements *switch*, Rules `UNRESOLVED_ADDRESS`)."""
    text = KEPT.replace("universes:\n", SWITCHES + "universes:\n", 1)
    files = {"astra.yaml": text, "sub/astra.yaml": SUB % "output1"}
    assert unresolved(api.validate(repository(tmp_path, files))) == []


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
switches:
  switch1:
    decision: decision1
    cases: {a: shared, b: output1}
  shared:
    decision: decision1
    cases: {a: output1}
"""


def test_an_id_an_input_and_a_switch_share_breaks_only_ambiguous_id(tmp_path: Path) -> None:
    """An entry of `inputs`, or a case, whose id is both an input and a
    switch names nothing, as one an input and an output share, and breaks `AMBIGUOUS_ID`, not
    this rule."""
    report = api.validate(repository(tmp_path, {"astra.yaml": AMBIGUOUS}))
    assert unresolved(report) == []
    assert "AMBIGUOUS_ID" in {d.code for d in report.diagnostics}


@pytest.mark.parametrize(
    ("analyses", "codes"),
    [
        ("{sub: {path: nothere}}", ["MISSING_DECLARED_ANALYSIS"]),
        ("{sub: {path: ..}}", ["DECLARATION_OUTSIDE_REPOSITORY"]),
        ("{sub: {path: bad}}", ["UNKNOWN_FIELD"]),
    ],
)
def test_no_address_through_an_undetermined_analysis_is_checked(
    tmp_path: Path, analyses: str, codes: list[str]
) -> None:
    """In the files that declare an undetermined analysis, no address through that declaration
    is checked; the declaration's own code is reported."""
    text = (
        KEPT.replace(
            "analyses:\n  sub: {path: sub}\n  again: {path: ./sub/}\n  self: {path: .}\n",
            f"analyses: {analyses}\n",
        )
        .replace("again.", "sub.")
        .replace("self.", "")
    )
    files = {
        "astra.yaml": text,
        "data/input1.csv": "1\n",
        "bad/astra.yaml": SUB % "output1" + "name: x\n",
    }
    report = api.validate(repository(tmp_path, files))
    assert unresolved(report) == []
    assert [d.code for d in report.diagnostics] == codes


REMOTE = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  once:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  each:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
switches:
  gate:
    decision: decision1
    cases: {a: once, b: each}
universes:
  v1:
    decisions: {decision1: a}
"""
"""A remote with an input, an output with one result, `once`, one with results per universe,
`each`, a switch, `gate`, and a universe, `v1`."""

THROUGH = """\
spec_version: "0.1.0"
analyses:
  upstream: %s
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  reader:
    type: metric
    format: json
    inputs: [upstream.input1, upstream.once, upstream.each#v1, upstream.gate#v1, upstream.each,
      upstream.gate]
    decisions: [decision1, upstream.decision1]
    recipe:
      command: python make.py '{output}'
switches:
  local:
    decision: upstream.decision1
    cases: {a: upstream.once, b: upstream.each}
universes:
  u1:
    decisions: {decision1: a, upstream.decision1: a}
findings:
  insight1:
    claim: Read through a remote.
    evidence: [{artifact: upstream.once}, {artifact: "upstream.each#v1"}, {artifact: upstream.each}]
"""
"""An analysis that names `REMOTE`'s elements, declared by `url` and `commit`."""

DECIDING = [
    ("astra.yaml", "/outputs/reader/decisions/1", None),
    ("astra.yaml", "/switches/local/decision", None),
    ("astra.yaml", "/universes/u1/decisions", "upstream.decision1"),
]
"""Where `THROUGH` names a decision through `upstream`."""


def test_nothing_names_a_decision_through_a_commit(tmp_path: Path) -> None:
    """Rules `UNRESOLVED_ADDRESS`: no `decisions` entry, switch's `decision` or universe key names
    a decision through a declaration with a `commit`; and without a pin, an entry of `inputs`, a
    case or an `artifact` names through one only an input or an output with one result, not an
    output with results per universe or a switch."""
    upstream = by_url(tmp_path / "upstream", {"astra.yaml": REMOTE, "data/input1.csv": "1\n"})
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": THROUGH % upstream}))
    assert unresolved(report) == [
        ("astra.yaml", "/outputs/reader/inputs/4", None),
        ("astra.yaml", "/outputs/reader/inputs/5", None),
        DECIDING[0],
        DECIDING[1],
        ("astra.yaml", "/switches/local/cases/b", None),
        DECIDING[2],
        ("astra.yaml", "/findings/insight1/evidence/2/artifact", None),
    ]
    assert {d.code for d in report.diagnostics} == {"UNRESOLVED_ADDRESS"}
    found = {d.location.pointer: d.message for d in report.diagnostics}
    assert found["/switches/local/decision"] == (
        "`upstream.decision1` goes through `upstream`, which has a `commit`: name a decision of "
        "this analysis or of a sub-analysis"
    )
    assert found["/outputs/reader/inputs/4"] == (
        "`upstream.each` has results per universe, through `upstream` with a `commit`: pin it, "
        "as `upstream.each#<universe>`"
    )
    assert found["/outputs/reader/inputs/5"] == (
        "`upstream.gate` is a switch, through `upstream` with a `commit`: pin it, as "
        "`upstream.gate#<universe>`"
    )


def test_a_decision_through_a_commit_breaks_it_whatever_it_reaches(tmp_path: Path) -> None:
    """Through a declaration with a `commit` whose remote can't be reached, a decision still names
    nothing, as the declaration says so; what is read through it isn't checked."""
    unreachable = f"{{url: 'file:///nowhere/r.git', commit: '{'0' * 40}'}}"
    report = api.validate(repository(tmp_path, {"astra.yaml": THROUGH % unreachable}))
    assert unresolved(report) == DECIDING
    assert {d.code for d in report.diagnostics} == {"REMOTE_UNREACHABLE", "UNRESOLVED_ADDRESS"}
