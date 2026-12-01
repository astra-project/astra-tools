"""Names: `UNRESOLVED_ADDRESS`, in every field its rows list (Rules), a switch's `decision` and
cases too, an `artifact` that names a switch, a decision named through a declaration with a
`commit`, and what varies between universes read without a pin through one; and where it isn't
checked: through an undetermined analysis, or for an id two kinds share.

The breaking cases share one stack, whose every address names nothing; the keeping ones another,
whose every address resolves, through spellings, `self: {path: .}` and `..` too."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from tests.conftest import head, repository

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

BROKEN = """\
spec_version: "0.1.0"
analyses:
  sub: {path: sub}
  self: {path: .}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input9, sub.output9, nothere.output1, sub.decision1#u1]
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
    claim: The input isn't an output, nor is the switch.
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
    options: {a: {}, b: {}}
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
    files = {"astra.yaml": BROKEN, "sub/astra.yaml": SUB % "output9"}
    return api.validate(repository(tmp_path_factory.mktemp("broken"), files))


def test_every_address_field_breaks_it(broken: api.ValidationReport) -> None:
    """An address that doesn't resolve to an element of its field's kind, in each field the
    rule's rows list; each written address is reported once, not again in the universe that
    takes it."""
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
    assert (entry.level, entry.location.line, entry.location.column) == ("error", 14, 22)
    assert "`sub` has no input or output or switch `output9`" in entry.message
    key = found["/universes/u1/decisions", "sub.decision9"]
    assert (key.location.line, key.location.column) == (27, 45)
    assert (
        "this file declares no analysis `nothere`"
        in found["/outputs/output1/inputs/2", None].message
    )


def test_a_switch_names_a_decision_and_its_cases_an_input_output_or_switch(
    broken: api.ValidationReport,
) -> None:
    """Rules `UNRESOLVED_ADDRESS`: a switch's `decision` names a decision, and a case an input,
    an output or a switch."""
    found = {d.location.pointer: d for d in broken.diagnostics if d.code == "UNRESOLVED_ADDRESS"}
    assert "this analysis has no decision `nothere`" in found["/switches/switch9/decision"].message
    case = found["/switches/switch9/cases/a"].message
    assert "this analysis has no input or output or switch `nothing`" in case


def test_an_artifact_names_an_output_never_a_switch(broken: api.ValidationReport) -> None:
    """Evidence cites an output, which has results of its own: an `artifact` naming a switch
    names nothing, and the message says to cite the output that reads it."""
    found = {d.location.pointer: d for d in broken.diagnostics if d.code == "UNRESOLVED_ADDRESS"}
    artifact = found["/findings/insight1/evidence/1/artifact"].message
    assert "`gate` is a switch of this analysis, and evidence cites an output" in artifact
    assert "has no output `input1`" in found["/findings/insight1/evidence/0/artifact"].message


SWITCHES = """\
switches:
  switch1:
    decision: sub.decision1
    cases: {a: sub.output1#u1, b: again.output1}
  switch2:
    decision: self.decision1
    cases: {a: switch1, b: self.output2}
  on_inputs:
    decision: decision1
    cases: {a: input1, b: sub.parent.input1}
"""
"""Switches whose `decision` and cases resolve through spellings: `switch2` nests `switch1`,
and `on_inputs`'s cases name inputs."""


def test_every_field_keeps_it_where_its_address_resolves(tmp_path: Path) -> None:
    """Through two spellings of `sub`, `self: {path: .}`, and `sub`'s `..` back to the
    analysis; a switch's `decision` and cases too."""
    files = {"astra.yaml": KEPT + SWITCHES, "sub/astra.yaml": SUB % "output1"}
    report = api.validate(repository(tmp_path, files))
    assert unresolved(report) == []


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
    """An entry of `inputs`, or a case, whose id is both an input and a switch names nothing,
    as one an input and an output share, and breaks `AMBIGUOUS_ID`, not this rule."""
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


# --- through a declaration with a commit ---

DECIDED = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  once:
    type: data
    format: csv
    inputs: [input1]
    recipe:
      command: python make.py '{inputs.input1}' '{output}'
  each:
    type: data
    format: csv
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
switches:
  pick:
    decision: d
    cases: {a: once, b: each}
universes:
  v1:
    decisions: {d: a}
"""
"""An analysis with an input, an output with one result, `once`, one with results per
universe, `each`, a switch and a universe `v1`, to be declared at a commit."""


def reading(analyses: str, inputs: str, decisions: str = "", keys: str = "") -> str:
    """An analysis that declares `analyses` (a flow map), whose `result` reads `inputs` and is
    made with `decisions` beside its own `decision1`, which `u1` sets with `keys`."""
    listed = ", ".join(filter(None, ("decision1", decisions)))
    selection = ", ".join(filter(None, ("decision1: a", keys)))
    return f"""\
spec_version: "0.1.0"
analyses: {analyses}
decisions:
  decision1:
    options: {{a: {{}}, b: {{}}}}
outputs:
  result:
    type: metric
    format: json
    inputs: [{inputs}]
    decisions: [{listed}]
    recipe:
      command: python make.py '{{output}}'
universes:
  u1:
    decisions: {{{selection}}}
"""


@pytest.fixture
def upstream(tmp_path: Path) -> str:
    """`DECIDED`, the analysis at the top of a repository, declared by `url` and `commit`."""
    top = repository(tmp_path / "upstream", {"astra.yaml": DECIDED, "data/input1.csv": "1\n"})
    return f"{{url: '{top.as_uri()}', commit: '{head(top)}'}}"


def test_a_decision_named_through_a_declaration_with_a_commit_breaks_it(
    tmp_path: Path, upstream: str
) -> None:
    """Rules `UNRESOLVED_ADDRESS`: an output's `decisions`, a switch's `decision` and a
    universe's keys name a decision of the analysis or of one of its sub-analyses; through a
    declaration with a `commit`, by `url` or by `path`, what is named is another analysis's,
    which only its own universes set (cases 132 and 133)."""
    top = repository(tmp_path / "root", {"astra.yaml": DECIDED, "data/input1.csv": "1\n"})
    analyses = f"{{upstream: {upstream}, previous: {{path: ., commit: '{head(top)}'}}}}"
    text = reading(analyses, "previous.once", "upstream.d", "previous.d: a")
    text += "switches:\n  chosen:\n    decision: upstream.d\n    cases: {a: previous.once}\n"
    report = api.validate(repository(top, {"astra.yaml": text}))
    assert unresolved(report) == [
        ("astra.yaml", "/outputs/result/decisions/1", None),
        ("astra.yaml", "/universes/u1/decisions", "previous.d"),
        ("astra.yaml", "/switches/chosen/decision", None),
    ]
    messages = [d.message for d in report.diagnostics if d.code == "UNRESOLVED_ADDRESS"]
    assert messages[0] == (
        "`upstream.d` goes through `upstream`, declared by `url` and `commit`, whose analysis is "
        "only read: a decision is named only as one of this analysis or of its sub-analyses"
    )
    assert "`previous`, declared with a `commit`" in messages[1]


def test_without_a_pin_only_what_has_one_result_is_read_through_a_commit(
    tmp_path: Path, upstream: str
) -> None:
    """Through a declaration with a `commit`, an address without a pin names only an input or
    an output with one result: an output with results per universe, or a switch, read without a
    pin breaks the rule (case 098), in `inputs`, a case and an `artifact`; pinned, each names
    the result in that analysis's own universe."""
    inputs = "upstream.input1, upstream.once, upstream.each, upstream.pick, upstream.each#v1"
    text = reading(f"{{upstream: {upstream}}}", inputs + ", upstream.pick#v1")
    text += "switches:\n  chosen:\n    decision: decision1\n    cases: {a: upstream.each}\n"
    text += (
        "findings:\n  insight1:\n    claim: It varies.\n"
        "    evidence: [{artifact: upstream.each}, {artifact: 'upstream.each#v1'}]\n"
    )
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": text}))
    assert unresolved(report) == [
        ("astra.yaml", "/outputs/result/inputs/2", None),
        ("astra.yaml", "/outputs/result/inputs/3", None),
        ("astra.yaml", "/switches/chosen/cases/a", None),
        ("astra.yaml", "/findings/insight1/evidence/0/artifact", None),
    ]
    messages = {
        d.location.pointer: d.message for d in report.diagnostics if d.code == "UNRESOLVED_ADDRESS"
    }
    assert messages["/outputs/result/inputs/2"].endswith(
        "it names an output with results per universe, and without a pin an address through it "
        "names only an input or an output with one result: pin one of that analysis's universes"
    )
    assert "it names a switch" in messages["/outputs/result/inputs/3"]


def test_a_decision_through_an_unreachable_declaration_with_a_commit_breaks_it(
    tmp_path: Path,
) -> None:
    """Whatever the remote holds, a decision named through a declaration with a `commit` isn't
    one of the analysis or of its sub-analyses, so the rule is broken even where its commit
    can't be got, beside `REMOTE_UNREACHABLE`; an input read through it isn't judged."""
    nowhere = f"{{url: 'file:///nowhere/at/all.git', commit: '{'0' * 40}'}}"
    text = reading(f"{{gone: {nowhere}}}", "gone.input1", "gone.d", "gone.d: a")
    report = api.validate(repository(tmp_path, {"astra.yaml": text}), offline=True)
    assert sorted(d.code for d in report.diagnostics) == [
        "REMOTE_UNREACHABLE",
        "UNRESOLVED_ADDRESS",
        "UNRESOLVED_ADDRESS",
    ]
    assert unresolved(report) == [
        ("astra.yaml", "/outputs/result/decisions/1", None),
        ("astra.yaml", "/universes/u1/decisions", "gone.d"),
    ]
