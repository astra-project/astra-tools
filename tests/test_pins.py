"""Pins, the universe each names and `UNKNOWN_PIN_UNIVERSE`, and outputs with results per
universe or one result. `PIN_NOT_IDENTIFIED` is tested with switches.

The stacks are the worked example with an `output3` with one result, an `output4` with results
per universe, and `output6`, which reads `output4` unpinned and pinned to `u2`, and pins an
input; and a root beside `subanalysis`, a remote with universes of its own, with a pin for each
way to name no universe; and a pin into a universe of `subanalysis` that leaves its `inner`'s
decision unset.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.analysis.universes import pins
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


def files(text: str) -> dict[str, str]:
    return {"astra.yaml": text, "data/input1.csv": "1\n"}


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("kept"), files(KEPT))


def test_outputs_with_results_per_universe_or_one_result(kept: Path) -> None:
    """`output1` and `output4` list `decisions`, and
    `output6` reads `output4` without a pin; `output2` reads `output1` pinned to each universe,
    and `output3` reads only `input1`, so both have one result."""
    stack = bind(WorktreeReader(kept, Repository(kept)), "")[0]
    assert stack is not None
    per_universe = Context(stack, Catalogue.load()).per_universe
    assert {element.id for element in per_universe} == {"output1", "output4", "output6"}
    assert Element(Identity(""), "output", "output2") not in per_universe


def test_a_stack_whose_pins_name_universes_is_valid(kept: Path) -> None:
    """`output6` and the evidence pin `output4` to `u2`; a pin on an input
    names a universe and changes nothing else."""
    assert api.validate(kept).diagnostics == ()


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
universes:
  u1:
    decisions: {decision1: a}
  v1:
    decisions: {decision1: b}
"""
"""`subanalysis`, the top of a repository of its own, with universes `u1` and `v1` of its own."""

PINNING = """\
spec_version: "0.1.0"
analyses:
  subanalysis: <subanalysis>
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
      - subanalysis.output1#u1   # subanalysis's own u1, though the root has a u1
      - subanalysis.output1#v1   # subanalysis's own v1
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
      - nothere.output1#v9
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
"""`output5`, and in `output6` a pin for each way to name no universe."""


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The root, in a folder beside `subanalysis`, a remote."""
    top = tmp_path_factory.mktemp("pinning")
    files = {"astra.yaml": SUBANALYSIS, "data/input1.csv": "2\n"}
    subanalysis = by_url(top / "subanalysis", files)
    files = {"astra.yaml": PINNING.replace("<subanalysis>", subanalysis), "data/input1.csv": "1\n"}
    return repository(top / "root", files)


def test_a_pin_names_a_universe_of_the_top_of_its_elements_repository(pinning: Path) -> None:
    """`subanalysis.output1#u1` and `#v1` name `subanalysis`'s own `u1` and `v1`, as it is at the
    top of the repository `output1` is read from, though the root has a `u1` too; `output1#u2`
    names the root's `u2`, and a pin on an input names a universe too."""
    stack = bind(WorktreeReader(pinning, Repository(pinning)), "")[0]
    assert stack is not None
    root = Identity("")
    named = {
        r.pointer: pinned
        for r, pinned in pins(stack).items()
        if r.file == root and r.pointer[:2] == ("outputs", "output5")
    }
    subanalysis = Identity("", head(pinning.parent / "subanalysis"))
    assert named == {
        ("outputs", "output5", "inputs", 0): Element(subanalysis, "universe", "u1"),
        ("outputs", "output5", "inputs", 1): Element(subanalysis, "universe", "v1"),
        ("outputs", "output5", "inputs", 2): Element(root, "universe", "u2"),
        ("outputs", "output5", "inputs", 3): Element(root, "universe", "u1"),
    }


def test_a_pin_that_names_no_universe_breaks_unknown_pin_universe(pinning: Path) -> None:
    """The analysis at the top of the element's repository, `subanalysis` or the root, has no
    universe of the pin's id; and evidence pins as `Output.inputs` does. A reference that names
    nothing isn't checked. The message names that analysis."""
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
        ("/findings/insight1/evidence/0/artifact", "error"),
    ]
    messages = [d.message for d in report.diagnostics if d.code == "UNKNOWN_PIN_UNIVERSE"]
    assert messages[0] == (
        "`subanalysis`, the top of its repository, has no universe `v9`: pin one of its universes"
    )
    assert messages[1] == (
        "the top of this repository, `.`, has no universe `v1`: pin one of its universes"
    )


INNER = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {x: {}, y: {}}
outputs:
  out:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
"""
"""`inner`, a sub-analysis of `subanalysis`, whose `out` lists its decision `d`."""


def test_a_universe_a_pin_names_that_leaves_a_decision_unset_breaks_only_missing_decision(
    tmp_path: Path,
) -> None:
    """`subanalysis`'s universes leave `inner.d` unset, which `subanalysis.inner.out#v1` reads:
    `MISSING_DECISION` reports each universe, and the pin, whose target has a result in `v1`,
    breaks no rule of its own."""
    files = {"astra.yaml": "analyses: {inner: {path: inner}}\n" + SUBANALYSIS}
    files |= {"inner/astra.yaml": INNER, "data/input1.csv": "2\n"}
    subanalysis = by_url(tmp_path / "subanalysis", files)
    root = (
        f'spec_version: "0.1.0"\nanalyses:\n  subanalysis: {subanalysis}\noutputs:\n'
        "  output5:\n    type: table\n    format: csv\n"
        "    inputs: [subanalysis.inner.out#v1]\n"
        "    recipe:\n      command: python make.py '{output}'\n"
    )
    report = api.validate(repository(tmp_path / "root", {"astra.yaml": root}))
    assert [d.code for d in report.diagnostics] == ["MISSING_DECISION", "MISSING_DECISION"]
