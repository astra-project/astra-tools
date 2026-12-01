"""Pins, and outputs with results per universe or one result: the universe each pin names,
`UNKNOWN_PIN_UNIVERSE` and `PIN_NOT_IDENTIFIED`.

The first stack is the worked example with an `output3` with one result, an `output4` with
results per universe, and `output6`, which reads `output4` unpinned and pinned to `u2`, and pins
an input. The next pins outputs of `subanalysis`, the top of a repository of its own declared by
`url`, which declares another, `inner`; then a sub-analysis pins the top's universe, the analysis
pins its own earlier commit's, and switches take no case where a pin reads them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, Stack, bind
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import by_url, head, repository

ROOT = """\
spec_version: "0.1.0"
inputs:
  input1:
    path: data/input1.csv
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
  output2:
    type: table
    format: csv
    inputs: [output1#u1, output1#u2]
    recipe:
      command: python src/output2.py '{inputs.output1#u1}' '{inputs.output1#u2}' '{output}'
  output3:
    type: data
    format: csv
    inputs: [input1]
    recipe:
      command: python src/output3.py '{inputs.input1}' '{output}'
  output4:
    type: figure
    format: png
    decisions: [decision1]
    recipe:
      command: python src/output4.py '{output}'
  output6:
    type: table
    format: csv
    inputs: [output4, output4#u2, input1#u1]
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}
"""
"""The worked example, an `output3` with one result and an `output4` with results per universe;
`output6` reads `output4` unpinned and pinned to `u2`, and pins an input."""

KEPT = (
    ROOT + "findings:\n  insight1:\n    claim: Figure 4.\n    evidence: [{artifact: output4#u2}]\n"
)

TOP = Identity("")


def files(text: str) -> dict[str, str]:
    return {"astra.yaml": text, "data/input1.csv": "1\n"}


def bound(top: Path) -> Stack:
    stack = bind(WorktreeReader(top, Repository(top)))[0]
    assert stack is not None
    return stack


def context(top: Path) -> Context:
    return Context(bound(top), Catalogue.load())


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("kept"), files(KEPT))


def test_outputs_with_results_per_universe_and_one_result(kept: Path) -> None:
    """`output1` and `output4` list `decisions`, and `output6` reads `output4` without a pin;
    `output2` reads `output1` pinned to each universe, and `output3` reads only `input1`, so
    both have one result."""
    per_universe = context(kept).per_universe
    assert {element.id for element in per_universe} == {"output1", "output4", "output6"}
    assert Element(TOP, "output", "output2") not in per_universe


def test_a_stack_whose_pins_name_universes_is_valid(kept: Path) -> None:
    """`output6` and the evidence pin `output4` to `u2`; a pin on an input names a universe and
    changes nothing else."""
    assert api.validate(kept).diagnostics == ()


# --- the universe each pin names: UNKNOWN_PIN_UNIVERSE ---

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
"""
"""`subanalysis`, the top of a repository of its own, with universes `u1` and `v1` of its own,
declaring `inner`, the top of another."""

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
"""`subanalysis`'s `inner`, with a universe `w1` of its own."""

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
      - subanalysis.output1#u1         # subanalysis's own u1, not this analysis's
      - again.output1#u1               # the same, through another declaration
      - subanalysis.output1#v1         # subanalysis's own v1
      - output1#u2
      - input1#u1
      - subanalysis.inner.output2#w1   # inner's own w1
    recipe:
      command: python make.py '{output}'
  output6:
    type: table
    format: csv
    inputs:
      - subanalysis.output1#v9         # subanalysis has no v9
      - output1#v1                     # this analysis has no v1, whoever has
      - input1#v1
      - subanalysis.output1#u2         # this analysis's u2 isn't subanalysis's
      - nothere.output1#v9             # names nothing
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}
findings:
  insight1:
    claim: The two universes differ.
    evidence: [{artifact: "output1#u9"}, {artifact: "subanalysis.output1#v1"}]
"""
"""`output5`, whose every pin names a universe, and in `output6` a pin for each way to name
none."""


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The analysis, in a folder beside `subanalysis` and `inner`, each a remote."""
    top = tmp_path_factory.mktemp("pinning")
    inner = by_url(top / "inner", {"astra.yaml": SUBANALYSIS_INNER})
    remote = {"astra.yaml": SUBANALYSIS.replace("<inner>", inner), "data/input1.csv": "2\n"}
    subanalysis = by_url(top / "subanalysis", remote)
    text = PINNING.replace("<subanalysis>", subanalysis)
    return repository(top / "root", {"astra.yaml": text, "data/input1.csv": "1\n"})


def test_a_pin_names_a_universe_of_the_top_of_its_elements_repository(pinning: Path) -> None:
    """`#u1` names `subanalysis`'s own `u1` for its element, through either declaration, and
    this analysis's `u1` for its own; `inner`'s element pins `inner`'s `w1`; a pin on an input
    names a universe too. No pin falls back to another analysis's universe."""
    found = context(pinning).pins
    named = {
        r.pointer: pinned
        for r, pinned in found.items()
        if r.file == TOP and r.pointer[:2] == ("outputs", "output5")
    }
    subanalysis = Identity("", head(pinning.parent / "subanalysis"))
    inner = Identity("", head(pinning.parent / "inner"))
    assert named == {
        ("outputs", "output5", "inputs", 0): Element(subanalysis, "universe", "u1"),
        ("outputs", "output5", "inputs", 1): Element(subanalysis, "universe", "u1"),
        ("outputs", "output5", "inputs", 2): Element(subanalysis, "universe", "v1"),
        ("outputs", "output5", "inputs", 3): Element(TOP, "universe", "u2"),
        ("outputs", "output5", "inputs", 4): Element(TOP, "universe", "u1"),
        ("outputs", "output5", "inputs", 5): Element(inner, "universe", "w1"),
    }


def test_a_pin_that_names_no_universe_breaks_unknown_pin_universe(pinning: Path) -> None:
    """The analysis at the top of the element's repository has no universe of the pin's id,
    though another analysis has one; and evidence pins as `Output.inputs` does. An address that
    names nothing isn't checked."""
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
    assert messages[0] == (
        "the pin `#v9` of `subanalysis.output1#v9` names no universe: the analysis `subanalysis` "
        "leads to, at the top of its repository, has no universe `v9` (its universes: `u1`, `v1`)"
    )
    assert messages[1] == (
        "the pin `#v1` of `output1#v1` names no universe: the analysis at the top of this file's "
        "repository has no universe `v1` (its universes: `u1`, `u2`)"
    )
    assert "UNRESOLVED_ADDRESS" in {
        d.code for d in report.diagnostics if d.location.pointer == "/outputs/output6/inputs/4"
    }


STAGE = """\
spec_version: "0.1.0"
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  output3:
    type: data
    format: csv
    decisions: [decision2]
    recipe:
      command: python make.py '{decisions.decision2}' '{output}'
  output4:
    type: data
    format: csv
    inputs: [output3#%s]
    recipe:
      command: python make.py '{inputs.output3#%s}' '{output}'
"""
"""A sub-analysis whose `output4` pins its own `output3` to a universe."""

STAGED = """\
spec_version: "0.1.0"
analyses:
  stage: {path: stage}
outputs:
  output1:
    type: metric
    format: json
    inputs: [stage.output4]
    recipe:
      command: python make.py '{inputs.stage.output4}' '{output}'
universes:
  u1:
    decisions: {stage.decision2: a}
"""


@pytest.mark.parametrize(("universe", "codes"), [("u1", []), ("u9", ["UNKNOWN_PIN_UNIVERSE"])])
def test_a_sub_analysiss_pin_names_a_universe_of_the_top(
    tmp_path: Path, universe: str, codes: list[str]
) -> None:
    """A sub-analysis has no universes: in its own file, `output3#u1` names `u1` of the
    analysis at the top of its repository (case 139), and a pin to a universe the top hasn't
    breaks the rule there."""
    stage = STAGE % (universe, universe)
    report = api.validate(repository(tmp_path, {"astra.yaml": STAGED, "stage/astra.yaml": stage}))
    assert [(d.code, d.location.file) for d in report.diagnostics] == [
        (code, "stage/astra.yaml") for code in codes
    ]
    if codes:
        assert "the analysis at the top of this file's repository has no universe `u9`" in (
            report.diagnostics[0].message
        )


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
    inputs: [output1#u1, previous.output1#u1]
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a}
"""


def test_a_pin_through_a_commit_names_that_commits_universe(tmp_path: Path) -> None:
    """Where `previous` names the analysis itself at an earlier commit and both have a `u1`,
    `output1#u1` names the working tree's `u1` and `previous.output1#u1` the `u1` of the
    analysis at that commit (case 059). Its result is a result from a commit, which `compared`
    reads beside the working tree's."""
    top = repository(tmp_path, {"astra.yaml": PREVIOUS, "data/input1.csv": "1\n"})
    commit = head(top)
    declared = f"analyses:\n  previous: {{path: ., commit: '{commit}'}}\ninputs:\n"
    later = PREVIOUS.replace("inputs:\n", declared, 1).split("universes:\n")[0] + COMPARED
    repository(top, {"astra.yaml": later})
    assert api.validate(top).diagnostics == ()
    found = context(top)
    earlier = Identity("", commit)
    pinned = {r.pointer[-1]: u for r, u in found.pins.items() if r.pointer[1] == "compared"}
    assert pinned == {
        0: Element(TOP, "universe", "u1"),
        1: Element(earlier, "universe", "u1"),
    }
    assert found.results == (
        (Element(TOP, "output", "output1"), Element(TOP, "universe", "u1")),
        (Element(TOP, "output", "compared"), None),
        (Element(earlier, "output", "output1"), Element(earlier, "universe", "u1")),
    )


# --- what a pin names in its universe: PIN_NOT_IDENTIFIED ---

GATED = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
  gated:
    type: metric
    format: json
    inputs: [gate]
    recipe:
      command: python make.py '{inputs.gate}' '{output}'
  result:
    type: table
    format: csv
    inputs: [gate#u1, gated#u1, gate#u2, gated#u2, chosen#u1]
    recipe:
      command: python make.py '{output}'
switches:
  gate:
    decision: decision1
    cases: {b: output1}
  chosen:
    decision: decision1
    cases: {a: gate#u2, b: output1}
  bad:
    decision: decision1
    cases: {a: gate#u1, b: output1}
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}
findings:
  insight1:
    claim: Gated in u1.
    evidence: [{artifact: "gated#u1"}, {artifact: "gated#u2"}]
"""
"""`gate` takes no case where `decision1` selects `a`, so neither it nor `gated`, which reads
it without a pin, has a result in `u1`; `chosen` takes `gate#u2` in `u1`, which does."""


def test_a_pinned_address_with_no_result_in_its_universe_breaks_pin_not_identified(
    tmp_path: Path,
) -> None:
    """A switch that takes no case in its pin's universe, and an output reading it without a
    pin, have no result there, in `inputs`, in a case and in an `artifact`; a pinned case read
    in its own pin's universe, which takes a case there, and pins where each has a result, keep
    the rule."""
    report = api.validate(repository(tmp_path, {"astra.yaml": GATED}))
    assert [(d.code, d.location.pointer) for d in report.diagnostics] == [
        ("PIN_NOT_IDENTIFIED", "/outputs/result/inputs/0"),
        ("PIN_NOT_IDENTIFIED", "/outputs/result/inputs/1"),
        ("PIN_NOT_IDENTIFIED", "/switches/bad/cases/a"),
        ("PIN_NOT_IDENTIFIED", "/findings/insight1/evidence/0/artifact"),
    ]
    messages = [d.message for d in report.diagnostics]
    assert messages[0] == (
        "`gate#u1` pins `gate` to `u1`, where it has no result: `gate` has no case in `u1` for "
        "`a`, the option its decision selects there. Pin a universe where it has one"
    )
    assert messages[1].startswith("`gated#u1` pins `gated` to `u1`, where it has no result:")
    assert all(d.level == "error" for d in report.diagnostics)
