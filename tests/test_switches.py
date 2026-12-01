"""Switches (Elements *switch*, *takes*), and the validator's rules on them and on what reads
them (Rules): `UNRESOLVED_ADDRESS`, `AMBIGUOUS_ID`, `UNKNOWN_OPTION`, `OUTPUT_CYCLE`,
`MISSING_DECISION` and `PIN_NOT_IDENTIFIED`, with what a name that names nothing, a switch
undetermined in a universe and a universe with no selections leave unchecked.

Binding first (`stack.bind`), then the validator (`api.validate`). Which files are valid is the
conformance suite's to say; these tests pin astra-tools' own part: where each diagnostic is
reported (its file, pointer and key), its level, and what its message says.

The stacks are Elements' running example with its switch `switch1` and `output6`, reading
`stage` and `upstream`; a switch that chooses between two sub-analyses, `fast` and `slow`
(Elements), with a `tools` whose `unused` nothing reads; nested switches; a switch of an
analysis read at a commit; and small stacks, one for each rule.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.reader import worktree
from tests.conftest import MINIMAL, by_url, git, repository

ROOT = Identity("")

Seen = tuple[str, str, str, str | None]
"""A diagnostic as these tests compare it: its code, file, pointer and key."""


def ordered(seen: Iterable[Seen]) -> list[Seen]:
    """`seen` in an order of their own, so that a list is compared whatever order the report
    gives."""
    return sorted(seen, key=lambda s: (s[0], s[1], s[2], s[3] or ""))


def found(report: api.ValidationReport) -> list[Seen]:
    """Every diagnostic of `report`."""
    return ordered(
        (d.code, d.location.file, d.location.pointer, d.location.key) for d in report.diagnostics
    )


def validated(top: Path, files: Mapping[str, str]) -> api.ValidationReport:
    """The report on the stack of `files`, committed in a repository at `top`."""
    return api.validate(repository(top, files))


def output(id_: str, inputs: str | None = None, decisions: str | None = None) -> str:
    """An entry of `outputs`, `id_`, with `inputs` and `decisions` (flow lists) where given."""
    text = f"  {id_}:\n    type: metric\n    format: json\n"
    if inputs is not None:
        text += f"    inputs: {inputs}\n"
    if decisions is not None:
        text += f"    decisions: {decisions}\n"
    return text + "    recipe:\n      command: python make.py '{output}'\n"


def switch(id_: str, decision: str, cases: str) -> str:
    """An entry of `switches`, `id_`, on `decision`, with `cases` (a flow map)."""
    return f"  {id_}:\n    decision: {decision}\n    cases: {cases}\n"


def switches(*entries: str) -> str:
    """A file's `switches`, holding `entries`."""
    return "switches:\n" + "".join(entries)


# --- Elements' running example ---

RUNNING = """\
spec_version: "0.1.0"
analyses:
  stage: {path: stage}
  upstream: {path: upstream}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options:
      a: {}
      b: {}
      c:
        excluded: It needs data this analysis doesn't have.
  decision3:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, stage.output3, upstream.output4]
    decisions: [decision1, stage.decision2]
    recipe:
      command: >-
        python src/output1.py '{inputs.input1}' '{inputs.stage.output3}'
        '{inputs.upstream.output4}' '{decisions.decision1}' '{decisions.stage.decision2}'
        '{output}'
  output2:
    type: table
    format: csv
    inputs: [output1#u1, output1#u2]
    recipe:
      command: python src/output2.py {inputs} '{output}'
  output6:
    type: figure
    format: png
    inputs: [switch1]
    decisions: [decision3]
    recipe:
      command: python src/output6.py '{inputs.switch1}' '{decisions.decision3}' '{output}'
switches:
  switch1:
    decision: decision1
    cases:
      b: stage.output3
universes:
  u1:
    decisions:
      decision1: b
      decision3: a
      stage.decision2: b
  u2:
    derived_from: u1
    decisions: {decision1: a}
findings:
  insight1:
    claim: The two universes give different results.
    evidence:
      - artifact: output2
"""
"""Elements' `analysis`, with its switch: `switch1` takes `stage.output3` in `u1`, where
`decision1` selects `b`, and nothing in `u2`, where it selects `a`, so `output6`, which reads it
without a pin and lists `decision3`, has a result in `u1` alone."""

RUNNING_STAGE = """\
spec_version: "0.1.0"
inputs:
  input2: {path: data/input2.csv}
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  output3:
    type: data
    format: csv
    inputs: [input2]
    decisions: [decision2]
    recipe:
      command: python src/output3.py '{inputs.input2}' '{decisions.decision2}' '{output}'
"""

RUNNING_UPSTREAM = """\
spec_version: "0.1.0"
outputs:
  output4:
    type: data
    format: csv
    recipe:
      command: python src/output4.py '{output}'
"""
"""`upstream`, a sub-analysis here: its `output4` has one result."""

RUNNING_FILES = {
    "astra.yaml": RUNNING,
    "data/input1.csv": "1\n",
    "stage/astra.yaml": RUNNING_STAGE,
    "stage/data/input2.csv": "2\n",
    "upstream/astra.yaml": RUNNING_UPSTREAM,
}


@pytest.fixture(scope="module")
def running(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("running"), RUNNING_FILES)


# --- nested switches, a pinned case and a case on an input ---

NESTED = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}, c: {}}
  decision2:
    options: {x: {}, y: {}}
outputs:
  fit:
    type: metric
    format: json
    decisions: [decision2]
    recipe:
      command: python fit.py '{decisions.decision2}' '{output}'
  reader:
    type: table
    format: csv
    inputs: [outer]
    recipe:
      command: python read.py '{inputs.outer}' '{output}'
switches:
  inner:
    decision: decision2
    cases: {x: fit, y: input1}
  outer:
    label: The outer switch
    decision: decision1
    cases: {a: inner, b: fit#w, c: input1}
universes:
  ua:
    decisions: {decision1: a, decision2: x}
  ub:
    decisions: {decision1: b, decision2: x}
  uc:
    decisions: {decision1: c, decision2: x}
  w:
    decisions: {decision1: a, decision2: y}
"""
"""`outer` nests `inner`, whose decision matters only where `outer` takes it: `reader` reads
`fit` in `ua` through both, `fit`'s result in `w` in `ub`, through a pinned case, and `input1`
in `uc` and `w`."""

NESTED_FILES = {"astra.yaml": NESTED, "data/input1.csv": "1\n"}


# --- a switch that chooses between sub-analyses ---

CHOOSING = """\
spec_version: "0.1.0"
analyses:
  fast: {path: fast}
  slow: {path: slow}
  tools: {path: tools}
decisions:
  method: {options: {quick: {}, careful: {}, manual: {}}}
  prior: {options: {flat: {}, informed: {}}}
outputs:
  refined:
    type: data
    format: csv
    inputs: [model, tools.helper]
    decisions: [prior]
    recipe:
      command: python refine.py {inputs} {decisions.prior} {output}
  report:
    type: report
    format: pdf
    inputs: [refined#q]
    recipe:
      command: python report.py {inputs} {output}
switches:
  model:
    decision: method
    cases: {quick: fast.fit, careful: slow.fit}
universes:
  q:
    decisions:
      method: quick
      prior: flat
      fast.decision5: x
      slow.decision5: y
      tools.decision6: p
  c: {derived_from: q, decisions: {method: careful}}
  m: {derived_from: q, decisions: {method: manual}}
"""
"""`model` takes `fast.fit` in `q`, `slow.fit` in `c` and nothing in `m`, where `method`
selects `manual`, which has no case: `refined` has a result in `q` and `c` only. Every universe
sets every decision of the analysis and its sub-analyses, `fast`'s, `slow`'s and `tools`'s too.
`report`, which has one result, pins `refined` in `q`."""

FIT = """\
spec_version: "0.1.0"
decisions:
  decision5:
    options: {x: {}, y: {}}
outputs:
  fit:
    type: data
    format: csv
    decisions: [decision5]
    recipe:
      command: python fit.py {decisions.decision5} {output}
"""
"""`fast` and `slow`: each an output `fit` listing a `decision5` of its own."""

TOOLS = """\
spec_version: "0.1.0"
decisions:
  decision6:
    options: {p: {}, r: {}}
outputs:
  helper:
    type: data
    format: csv
    recipe:
      command: python helper.py {output}
  unused:
    type: data
    format: csv
    decisions: [decision6]
    recipe:
      command: python unused.py {decisions.decision6} {output}
"""
"""`tools`: `helper`, with one result, and `unused`, the only output listing `decision6`, which
nothing reads."""

CHOOSING_FILES = {
    "astra.yaml": CHOOSING,
    "fast/astra.yaml": FIT,
    "slow/astra.yaml": FIT,
    "tools/astra.yaml": TOOLS,
}


def variant(text: str, *edits: tuple[str, str]) -> str:
    """`text` with each `(old, new)` of `edits` replaced, each `old` found exactly once."""
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


# --- A. binding ---


def test_a_switch_is_an_element_of_its_own_kind(running: Path) -> None:
    """Elements: a switch is an entry of `switches`, bound as an element of kind `switch`, and
    no entry of `outputs`: it makes nothing, and has no result of its own. An `inputs` entry may
    name one."""
    stack = bind(worktree(running))[0]
    assert stack is not None
    switch1 = Element(ROOT, "switch", "switch1")
    assert "switch1" not in stack.analysis(ROOT).outputs
    assert "switch1" in stack.analysis(ROOT).switches
    (entry,) = [r for r in stack.resolutions if r.pointer == ("outputs", "output6", "inputs", 0)]
    assert (entry.field, entry.written, entry.element) == ("inputs", "switch1", switch1)
    assert set(stack.switches) == {switch1}


def test_a_switchs_decision_and_cases_are_resolved_where_they_are_written(
    tmp_path: Path,
) -> None:
    """Elements: a switch's `decision` is a decision's address, and each value of its `cases` an
    address, pinned or not, of an input, an output or a switch. Each is resolved, its switch its
    owner: `decision` first, then each case in the order written, keyed by its option."""
    stack = bind(worktree(repository(tmp_path, NESTED_FILES)))[0]
    assert stack is not None
    outer = Element(ROOT, "switch", "outer")
    written = [r for r in stack.resolutions if r.owner == outer]
    assert [(r.field, r.pointer, r.written, r.option, r.pin, r.element) for r in written] == [
        (
            "decision",
            ("switches", "outer", "decision"),
            "decision1",
            None,
            None,
            Element(ROOT, "decision", "decision1"),
        ),
        (
            "case",
            ("switches", "outer", "cases", "a"),
            "inner",
            "a",
            None,
            Element(ROOT, "switch", "inner"),
        ),
        (
            "case",
            ("switches", "outer", "cases", "b"),
            "fit#w",
            "b",
            "w",
            Element(ROOT, "output", "fit"),
        ),
        (
            "case",
            ("switches", "outer", "cases", "c"),
            "input1",
            "c",
            None,
            Element(ROOT, "input", "input1"),
        ),
    ]
    resolved = stack.switches[outer]
    assert resolved.decision == written[0]
    assert dict(resolved.cases) == {"a": written[1], "b": written[2], "c": written[3]}
    assert set(stack.switches) == {outer, Element(ROOT, "switch", "inner")}


# --- B. the validator ---

NAMES = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options:
      a: {}
      b: {}
      c:
        excluded: It isn't what this analysis is for.
outputs:
  output1:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
"""
"""An analysis with no universes, ending in its `outputs`, to which each case below adds
outputs, then `switches` and findings."""

FINDING = """\
findings:
  finding1:
    claim: The switch is cited.
    evidence:
      - artifact: %s
"""


@pytest.mark.parametrize(
    "added, expected",
    [
        (switches(switch("s", "nothere", "{a: output1}")), ["/switches/s/decision"]),
        (switches(switch("s", "output1", "{a: output1}")), ["/switches/s/decision"]),
        (
            switches(switch("s", "decision1", "{a: nothing, b: output1}")),
            ["/switches/s/cases/a"],
        ),
        (
            switches(switch("s", "decision1", "{a: output1, b: output1}")) + FINDING % "s",
            ["/findings/finding1/evidence/0/artifact"],
        ),
        (
            switches(switch("s", "decision1", "{a: nothing, b: input1}")) + FINDING % "s",
            ["/switches/s/cases/a", "/findings/finding1/evidence/0/artifact"],
        ),
    ],
    ids=[
        "decision-names-nothing",
        "decision-names-an-output",
        "case-names-nothing",
        "evidence-cites-a-switch",
        "evidence-cites-a-switch-whose-case-names-nothing",
    ],
)
def test_unresolved_address_at_a_switch(tmp_path: Path, added: str, expected: list[str]) -> None:
    """Rules, `UNRESOLVED_ADDRESS`: a switch's `decision` names a decision, and no output; each
    of its `cases` an input, an output or a switch; and an `artifact` an output, never a switch,
    whatever its cases name."""
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    assert found(report) == ordered(
        ("UNRESOLVED_ADDRESS", "astra.yaml", pointer, None) for pointer in expected
    )


def test_evidence_citing_a_switch_says_to_cite_what_reads_it(tmp_path: Path) -> None:
    """Rules, `UNRESOLVED_ADDRESS`: evidence cites an output, which has results of its own, and
    the message says to cite the output that reads the switch."""
    added = switches(switch("s", "decision1", "{a: output1, b: output1}")) + FINDING % "s"
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    (diagnostic,) = report.diagnostics
    assert diagnostic.level == "error"
    assert diagnostic.message == (
        "`s` names nothing: `s` is a switch of this analysis, and evidence cites an output: cite "
        "the output that reads it"
    )


@pytest.mark.parametrize(
    "added",
    [
        output("reader", "[s]") + switches(switch("s", "decision1", "{a: input1, b: output1}")),
        output("reader", "[s]") + switches(switch("s", "decision1", "{a: output1, c: output1}")),
        output("reader", "[t]")
        + switches(
            switch("s", "decision1", "{a: input1, b: output1}"),
            switch("t", "decision1", "{a: s, b: output1#u1}"),
        )
        + "universes:\n  u1: {decisions: {decision1: a}}\n",
    ],
    ids=["a-case-on-an-input", "options-sharing-a-case", "a-nested-switch-and-a-pinned-case"],
)
def test_switches_naming_what_they_may_keep_unresolved_address(tmp_path: Path, added: str) -> None:
    """Elements: a case names an input, an output or a switch, pinned or not; options may share
    a case, and a case may name an excluded option (`c`)."""
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    assert found(report) == []


@pytest.mark.parametrize(
    "added, earlier, related",
    [
        (output("s") + switches(switch("s", "decision1", "{a: output1}")), "outputs", ["outputs"]),
        (switches(switch("input1", "decision1", "{a: output1}")), "inputs", ["inputs"]),
        (
            output("input1") + switches(switch("input1", "decision1", "{a: output1}")),
            "outputs and switches",
            ["inputs", "outputs"],
        ),
    ],
    ids=["a-switch-and-an-output", "a-switch-and-an-input", "an-input-an-output-and-a-switch"],
)
def test_a_switch_sharing_an_id_breaks_ambiguous_id(
    tmp_path: Path, added: str, earlier: str, related: list[str]
) -> None:
    """Rules, `AMBIGUOUS_ID`: no two inputs, outputs and switches of one `astra.yaml` share an
    id, as an address in `inputs` or `cases` names only one. It is reported at the switch, keyed
    by its id, with each earlier entry of that id as a related place."""
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    id_ = "s" if earlier == "outputs" else "input1"
    seen = found(report)
    assert ("AMBIGUOUS_ID", "astra.yaml", "/switches", id_) in seen
    (diagnostic,) = [
        d
        for d in report.diagnostics
        if d.code == "AMBIGUOUS_ID" and d.location.pointer == "/switches"
    ]
    assert diagnostic.level == "error"
    assert [(r.pointer, r.key) for r in diagnostic.related] == [
        (f"/{each}", id_) for each in related
    ]
    assert diagnostic.message.endswith(
        "of this file, and an address in `inputs` or `cases` names only one: rename one"
    )


def test_an_entry_naming_an_id_two_kinds_share_breaks_ambiguous_id_alone(tmp_path: Path) -> None:
    """Rules: an `inputs` entry whose id is both an output's and a switch's names nothing, and
    breaks `AMBIGUOUS_ID`, not `UNRESOLVED_ADDRESS`."""
    added = (
        output("s") + output("reader", "[s]") + switches(switch("s", "decision1", "{a: output1}"))
    )
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    assert found(report) == [("AMBIGUOUS_ID", "astra.yaml", "/switches", "s")]


def test_a_case_keyed_by_no_option_breaks_unknown_option(tmp_path: Path) -> None:
    """Rules, `UNKNOWN_OPTION`: each key of `cases` is an option of the switch's decision. It is
    reported at `cases`, keyed by the option misspelled; a case on the excluded `c` keeps the
    rule."""
    added = switches(switch("s", "decision1", "{a: output1, z: output1}"))
    report = validated(tmp_path / "broken", {"astra.yaml": NAMES + added, "data/input1.csv": ""})
    assert found(report) == [("UNKNOWN_OPTION", "astra.yaml", "/switches/s/cases", "z")]
    (diagnostic,) = report.diagnostics
    assert diagnostic.level == "error"
    assert diagnostic.message == (
        "`s` switches on `decision1`, which has no option `z` to key a case: its options are "
        "`a`, `b`, `c`"
    )
    added = switches(switch("s", "decision1", "{a: output1, c: output1}"))
    report = validated(tmp_path / "kept", {"astra.yaml": NAMES + added, "data/input1.csv": ""})
    assert found(report) == []


@pytest.mark.parametrize(
    "added, expected",
    [
        (
            output("out", "[s]") + switches(switch("s", "decision1", "{a: out}")),
            ["/outputs/out/inputs/0", "/switches/s/cases/a"],
        ),
        (
            switches(
                switch("t1", "decision1", "{a: t2, b: output1}"),
                switch("t2", "decision1", "{a: t1}"),
            ),
            ["/switches/t1/cases/a", "/switches/t2/cases/a"],
        ),
        (
            output("out", "[s]") + switches(switch("s", "decision1", "{c: out}")),
            ["/outputs/out/inputs/0", "/switches/s/cases/c"],
        ),
        (
            output("out", "[s]")
            + switches(switch("s", "decision1", "{a: out#u1}"))
            + "universes:\n  u1: {decisions: {decision1: a}}\n",
            ["/outputs/out/inputs/0", "/switches/s/cases/a"],
        ),
    ],
    ids=["an-output-and-a-switch", "two-switches", "a-case-on-an-excluded-option", "a-pinned-case"],
)
def test_a_case_on_a_cycle_breaks_output_cycle(
    tmp_path: Path, added: str, expected: list[str]
) -> None:
    """Rules, `OUTPUT_CYCLE`: no output or switch reads itself through `inputs` and `cases`, a
    case taken or not, on an excluded option too, pinned or not. It is reported at each entry
    and case on the cycle."""
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    assert found(report) == ordered(
        ("OUTPUT_CYCLE", "astra.yaml", pointer, None) for pointer in expected
    )


def test_an_output_reading_a_switch_that_doesnt_read_it_keeps_output_cycle(tmp_path: Path) -> None:
    added = output("out", "[s]") + switches(switch("s", "decision1", "{a: output1}"))
    report = validated(tmp_path, {"astra.yaml": NAMES + added, "data/input1.csv": "1\n"})
    assert found(report) == []


# --- MISSING_DECISION: a universe sets every decision ---


def test_the_running_example_breaks_no_rule(running: Path) -> None:
    """Elements and Results: `u1` sets `decision1`, `decision3` and `stage.decision2`, every
    decision of the analysis and its sub-analyses; `u2` takes them from `u1` and changes
    `decision1`, though `output6` has no result there."""
    assert found(api.validate(running)) == []


GATED = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
  decision2:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  output4:
    type: figure
    format: png
    inputs: [gate]
    recipe:
      command: python make.py '{inputs.gate}' '{output}'
switches:
  gate:
    decision: decision1
    cases: {b: output1}
universes:
  u1:
    decisions: {decision1: b, decision2: a}
  u2: {}
"""
"""`decision1` takes `output4`'s result away where it selects `a`; nothing lists or switches on
`decision2`; `u2` sets nothing."""


def test_a_universe_sets_every_decision_whatever_uses_it(tmp_path: Path) -> None:
    """Rules, `MISSING_DECISION`: a universe sets every decision of the analysis and its
    sub-analyses, the one a switch switches on and one that nothing lists or switches on alike.
    `u2` sets neither, each reported at the universe."""
    report = validated(tmp_path, {"astra.yaml": GATED})
    assert found(report) == [
        ("MISSING_DECISION", "astra.yaml", "/universes/u2", None),
        ("MISSING_DECISION", "astra.yaml", "/universes/u2", None),
    ]
    assert {d.message for d in report.diagnostics} == {
        f"`u2` selects nothing for `{decision}`: a universe sets every decision of the analysis "
        "and of its sub-analyses"
        for decision in ("decision1", "decision2")
    }
    assert found(validated(tmp_path / "set", {"astra.yaml": GATED.replace("u2: {}", "")})) == []


def test_a_sub_analysiss_decision_only_an_unread_output_lists_is_set(tmp_path: Path) -> None:
    """Rules, `MISSING_DECISION`: a universe sets the decisions of each sub-analysis, those that
    only an output nothing reads lists too. The root reads `tools.helper`, and nothing reads
    `tools.unused`, the only output listing `tools.decision6`."""
    root = variant(CHOOSING, ("      tools.decision6: p\n", ""))
    files = {**CHOOSING_FILES, "astra.yaml": root}
    report = validated(tmp_path, files)
    assert found(report) == ordered(
        [
            ("MISSING_DECISION", "astra.yaml", "/universes/q/decisions", None),
            ("MISSING_DECISION", "astra.yaml", "/universes/c/decisions", None),
            ("MISSING_DECISION", "astra.yaml", "/universes/m/decisions", None),
        ]
    )
    assert all("selects nothing for `tools.decision6`" in d.message for d in report.diagnostics)


# --- PIN_NOT_IDENTIFIED ---

PINNED = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  output2:
    type: table
    format: csv
    inputs: [gate#u1]
    recipe:
      command: python make.py '{inputs.gate#u1}' '{output}'
  reader:
    type: table
    format: csv
    inputs: [gate]
    recipe:
      command: python make.py '{inputs.gate}' '{output}'
switches:
  gate:
    decision: decision1
    cases: {b: output1}
  relay:
    decision: decision1
    cases: {a: gate#u1, b: output1}
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}
findings:
  finding1:
    claim: The reader is cited where it is pinned.
    evidence:
      - artifact: reader#u1
"""
"""`gate` is pinned to `u1`, where it has no case for `decision1`'s `a`, by an `inputs` entry
and a case, and `reader`, which reads it, by an `artifact`."""


def test_a_pin_to_a_universe_where_its_target_has_no_result_breaks_pin_not_identified(
    tmp_path: Path,
) -> None:
    """Rules, `PIN_NOT_IDENTIFIED`: every pinned address names, in its pin's universe, an
    output with a result there or a switch that takes there a case naming one; pins in `inputs`,
    in `cases` and in `artifact`. Each is reported at the pin, and says which switch has no case
    there."""
    report = validated(tmp_path, {"astra.yaml": PINNED})
    assert found(report) == ordered(
        ("PIN_NOT_IDENTIFIED", "astra.yaml", pointer, None)
        for pointer in (
            "/outputs/output2/inputs/0",
            "/switches/relay/cases/a",
            "/findings/finding1/evidence/0/artifact",
        )
    )
    for diagnostic in report.diagnostics:
        assert diagnostic.level == "error"
        assert "where it has no result" in diagnostic.message
        assert "`gate` has no case in `u1` for `a`" in diagnostic.message


def test_a_pin_to_a_universe_where_its_target_has_a_result_keeps_pin_not_identified(
    tmp_path: Path,
) -> None:
    text = PINNED.replace("gate#u1", "gate#u2").replace("reader#u1", "reader#u2")
    assert found(validated(tmp_path, {"astra.yaml": text})) == []


def test_a_pin_to_an_undetermined_switch_is_reported_by_its_cause(tmp_path: Path) -> None:
    """`u3` leaves `gate`'s decision unset, so whether `gate` takes a case there is
    undetermined, and `PIN_NOT_IDENTIFIED` isn't judged: `MISSING_DECISION` is the cause."""
    text = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  output2:
    type: table
    format: csv
    inputs: [gate#u3]
    recipe:
      command: python make.py '{inputs.gate#u3}' '{output}'
switches:
  gate:
    decision: decision1
    cases: {b: output1}
universes:
  u3: {}
"""
    assert found(validated(tmp_path, {"astra.yaml": text})) == [
        ("MISSING_DECISION", "astra.yaml", "/universes/u3", None)
    ]


def test_a_pin_to_a_universe_with_no_selections_is_reported_by_its_cause(tmp_path: Path) -> None:
    """A universe whose `derived_from` names nothing has no selections, so what `gate` takes
    there is undetermined: only `UNKNOWN_DERIVED_FROM` is reported."""
    root = variant(
        PINNED.replace("gate#u1", "gate#u9").replace("reader#u1", "reader#u9"),
        (
            "findings:\n",
            "  u9:\n    derived_from: nowhere\n    decisions: {decision1: a}\nfindings:\n",
        ),
    )
    assert found(validated(tmp_path, {"astra.yaml": root})) == [
        ("UNKNOWN_DERIVED_FROM", "astra.yaml", "/universes/u9/derived_from", None)
    ]


def test_a_pin_into_a_remote_reads_where_its_universe_sets_every_decision(
    tmp_path: Path,
) -> None:
    """Rules: a pin names a universe of the analysis at the top of the repository its element
    is read from, here `stage`'s own `v1`, at its commit, and that universe sets every decision
    of `stage` and its sub-analyses, `inner`'s too: without a key for `inner.decision4`,
    `MISSING_DECISION` is reported in `stage`'s file, at its commit."""
    root = """\
spec_version: "0.1.0"
analyses:
  stage: %s
outputs:
  result:
    type: metric
    format: json
    inputs: [stage.inner.output8#v1]
    recipe:
      command: python make.py '{inputs.stage.inner.output8#v1}' '{output}'
"""
    stage = """\
spec_version: "0.1.0"
analyses:
  inner: {path: inner}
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
universes:
  v1:
    decisions: {decision2: a}
"""
    inner = (
        'spec_version: "0.1.0"\n'
        "decisions:\n  decision4:\n    options: {a: {}, b: {}}\n"
        "outputs:\n" + output("output8", decisions="[decision4]")
    )
    files = {"astra.yaml": stage, "inner/astra.yaml": inner}
    report = validated(tmp_path / "unset", {"astra.yaml": root % by_url(tmp_path / "stage", files)})
    assert found(report) == [("MISSING_DECISION", "astra.yaml", "/universes/v1/decisions", None)]
    (diagnostic,) = report.diagnostics
    assert diagnostic.location.commit is not None
    assert "`v1` selects nothing for `inner.decision4`" in diagnostic.message
    files["astra.yaml"] = stage.replace("{decision2: a}", "{decision2: a, inner.decision4: a}")
    declared = by_url(tmp_path / "stage", files)
    assert found(validated(tmp_path / "set", {"astra.yaml": root % declared})) == []


# --- a sub-analysis's switches and decisions ---

STAGE_SWITCH = (
    """\
spec_version: "0.1.0"
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
"""
    + output("output3")
    + output("output4")
    + switches(switch("switch3", "decision2", "{a: output3, b: output4}"))
)
"""A `stage` whose `switch3` switches on its own `decision2`, and which has no universes."""


def test_a_sub_analysiss_switch_is_read_by_address(tmp_path: Path) -> None:
    """Elements: the root reads `stage.switch3`, and switches on `stage.decision2` itself; its
    universes set `stage.decision2`, as they set every decision of its sub-analyses, so where
    one doesn't, `MISSING_DECISION` is the one rule broken."""
    root = (
        'spec_version: "0.1.0"\nanalyses:\n  stage: {path: stage}\n'
        "decisions:\n  decision1:\n    options: {a: {}, b: {}}\n"
        "outputs:\n"
        + output("output1", "[stage.switch3]", "[decision1]")
        + output("output5", "[s]")
        + switches(switch("s", "stage.decision2", "{a: output1}"))
        + "universes:\n  u1:\n    decisions: {decision1: a}\n"
    )
    files = {"astra.yaml": root, "stage/astra.yaml": STAGE_SWITCH}
    report = validated(tmp_path / "unset", files)
    assert found(report) == [("MISSING_DECISION", "astra.yaml", "/universes/u1/decisions", None)]
    assert "selects nothing for `stage.decision2`" in report.diagnostics[0].message
    files["astra.yaml"] = root.replace("{decision1: a}", "{decision1: a, stage.decision2: a}")
    assert found(validated(tmp_path / "set", files)) == []


def test_a_decision_two_declarations_away_is_set_by_its_address(tmp_path: Path) -> None:
    """Rules, `MISSING_DECISION`: `stage`'s `sw` switches on `other.decision1`, a decision of
    `other`, which `stage` declares, so `other` is a sub-analysis too: the root's universes set
    its decision as `stage.other.decision1`."""
    root = (
        'spec_version: "0.1.0"\nanalyses:\n  stage: {path: stage}\n'
        "outputs:\n"
        + output("result", "[stage.output3]")
        + "universes:\n  u1:\n    decisions: {stage.decision2: a}\n"
    )
    stage = (
        'spec_version: "0.1.0"\nanalyses:\n  other: {path: ../other}\n'
        "decisions:\n  decision2:\n    options: {a: {}, b: {}}\n"
        "outputs:\n"
        + output("oa")
        + output("ob")
        + output("output3", "[sw]", "[decision2]")
        + switches(switch("sw", "other.decision1", "{a: oa, b: ob}"))
    )
    other = 'spec_version: "0.1.0"\ndecisions:\n  decision1:\n    options: {a: {}, b: {}}\n'
    files = {"astra.yaml": root, "stage/astra.yaml": stage, "other/astra.yaml": other}
    report = validated(tmp_path / "unset", files)
    assert found(report) == [("MISSING_DECISION", "astra.yaml", "/universes/u1/decisions", None)]
    assert "selects nothing for `stage.other.decision1`" in report.diagnostics[0].message
    files["astra.yaml"] = root.replace(
        "{stage.decision2: a}", "{stage.decision2: a, stage.other.decision1: b}"
    )
    assert found(validated(tmp_path / "set", files)) == []


def test_evidence_citing_a_sub_analysiss_switch_breaks_unresolved_address(tmp_path: Path) -> None:
    """Rules, `UNRESOLVED_ADDRESS`: evidence cites an output, so citing `stage.switch3` names
    nothing, through a declaration as in the file's own."""
    root = (
        MINIMAL
        + "analyses:\n  stage: {path: stage}\n"
        + "universes:\n  u1:\n    decisions: {stage.decision2: a}\n"
        + FINDING % "stage.switch3"
    )
    files = {"astra.yaml": root, "stage/astra.yaml": STAGE_SWITCH}
    report = validated(tmp_path, files)
    assert found(report) == [
        ("UNRESOLVED_ADDRESS", "astra.yaml", "/findings/finding1/evidence/0/artifact", None)
    ]
    assert "`switch3` is a switch of `stage`" in report.diagnostics[0].message


# --- a switch that chooses between sub-analyses ---


def test_a_switch_between_sub_analyses_breaks_no_rule(tmp_path: Path) -> None:
    """Elements: a switch can choose between analyses. Every universe sets both
    `fast.decision5` and `slow.decision5`, whichever case it takes, and `tools.decision6`."""
    assert found(validated(tmp_path, CHOOSING_FILES)) == []


CHOOSING_VARIANTS: Mapping[str, tuple[tuple[tuple[str, str], ...], list[Seen]]] = {
    "q-leaves-slow-decision5-unset": (
        (("      slow.decision5: y\n", ""),),
        [
            ("MISSING_DECISION", "astra.yaml", f"/universes/{u}/decisions", None)
            for u in ("q", "c", "m")
        ],
    ),
    "model-switches-on-fast-decision5": (
        (
            ("decision: method", "decision: fast.decision5"),
            ("{quick: fast.fit, careful: slow.fit}", "{x: fast.fit, y: slow.fit}"),
        ),
        [],
    ),
    "a-case-keyed-by-another-decisions-option": (
        (("{quick: fast.fit, careful: slow.fit}", "{quick: fast.fit, x: slow.fit}"),),
        [("UNKNOWN_OPTION", "astra.yaml", "/switches/model/cases", "x")],
    ),
    "m-selects-an-option-with-no-case-and-is-pinned": (
        (("[refined#q]", "[refined#m]"),),
        [("PIN_NOT_IDENTIFIED", "astra.yaml", "/outputs/report/inputs/0", None)],
    ),
}
"""Each change to `CHOOSING`'s root file, and what it then breaks."""


@pytest.mark.parametrize("name", CHOOSING_VARIANTS)
def test_what_a_switch_between_sub_analyses_breaks_once_changed(tmp_path: Path, name: str) -> None:
    """Rules:

    - `q` leaving `slow.decision5` unset leaves it unset in `c` and `m` too, which take `q`'s
      selections, though only `c` takes `slow.fit` (`MISSING_DECISION`);
    - `model` may switch on a sub-analysis's decision, `fast.decision5`;
    - a key of `cases` that isn't an option of `method` breaks `UNKNOWN_OPTION`;
    - `report` pinning `refined` to `m`, where `model` takes nothing, breaks
      `PIN_NOT_IDENTIFIED`."""
    edits, expected = CHOOSING_VARIANTS[name]
    files = {**CHOOSING_FILES, "astra.yaml": variant(CHOOSING, *edits)}
    assert found(validated(tmp_path, files)) == ordered(expected)


# --- a switch of an analysis read at a commit ---

LIB = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  one:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
  two:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
switches:
  sw:
    decision: d
    cases: {a: one}
universes:
  v1:
    decisions: {d: a}
  v2:
    decisions: {d: b}
"""

FROM_COMMIT = """\
spec_version: "0.1.0"
analyses:
  lib: {url: "%s", commit: "%s"}
outputs:
  result:
    type: metric
    format: json
    inputs: [lib.sw#v1]
    recipe:
      command: python make.py '{inputs.lib.sw#v1}' '{output}'
"""
"""A root that reads the switch of `lib`, declared by `url` and `commit`, pinned to `lib`'s own
`v1`: an analysis read at a commit is read only."""


def test_a_switch_of_an_analysis_from_a_commit_takes_the_case_written_there(
    tmp_path: Path,
) -> None:
    """Results: a switch of an analysis declared with a `commit` is read with its files at its
    commit, and a pin names a universe of the analysis at the top of the repository it is read
    from. There, `sw`'s case for `a` is `one`; at a later commit it has since become `two`.
    `result`, with one result, reads `lib.one`'s result in `lib`'s own `v1`."""
    remote = repository(tmp_path / "lib", {"astra.yaml": LIB})
    commit = git(remote, "rev-parse", "HEAD").strip()
    changed = LIB.replace("cases: {a: one}", "cases: {a: two}")
    repository(remote, {"astra.yaml": changed})
    top = repository(tmp_path / "root", {"astra.yaml": FROM_COMMIT % (remote.as_uri(), commit)})
    assert found(api.validate(top)) == []
    stack = bind(worktree(top))[0]
    assert stack is not None
    lib = Identity("", commit)
    (entry,) = [r for r in stack.resolutions if r.field == "inputs" and r.written == "lib.sw#v1"]
    assert entry.element == Element(lib, "switch", "sw")
    v1 = Element(lib, "universe", "v1")
    context = Context(stack, Catalogue.load())
    assert context.pins[entry] == v1
    taken = context.meaning.taken(entry.element, v1)
    assert taken is not None and taken.case is not None
    assert (taken.option, taken.case.written) == ("a", "one")
    through = context.meaning.through(entry, None)
    assert through is not None
    assert (through.target, through.universe) == (Element(lib, "output", "one"), v1)


def test_a_switch_of_an_analysis_from_a_commit_pinned_where_it_takes_nothing(
    tmp_path: Path,
) -> None:
    """Rules, `PIN_NOT_IDENTIFIED`: in `lib`'s `v2`, `d` selects `b`, for which `sw` has no
    case, so `lib.sw#v2` names nothing with a result there."""
    remote = repository(tmp_path / "lib", {"astra.yaml": LIB})
    commit = git(remote, "rev-parse", "HEAD").strip()
    text = (FROM_COMMIT % (remote.as_uri(), commit)).replace("lib.sw#v1", "lib.sw#v2")
    report = validated(tmp_path / "root", {"astra.yaml": text})
    assert found(report) == [("PIN_NOT_IDENTIFIED", "astra.yaml", "/outputs/result/inputs/0", None)]
    assert "where it has no result: `sw` has no case in `v2` for `b`" in (
        report.diagnostics[0].message
    )


@pytest.mark.parametrize(
    "added, pointer, says",
    [
        (output("result", "[lib.sw]"), "/outputs/result/inputs/0", "it names a switch"),
        (
            output("result", "[s]")
            + switches(switch("s", "decision1", "{a: lib.sw, b: lib.one#v1}")),
            "/switches/s/cases/a",
            "it names a switch",
        ),
        (
            output("result", "[s]") + switches(switch("s", "lib.d", "{a: input1}")),
            "/switches/s/decision",
            "a decision is named only as one of this analysis or of its sub-analyses",
        ),
    ],
    ids=["an-entry-reads-its-switch", "a-case-reads-its-switch", "a-switch-on-its-decision"],
)
def test_a_switch_through_a_commit_without_a_pin_breaks_unresolved_address(
    tmp_path: Path, added: str, pointer: str, says: str
) -> None:
    """Rules, `UNRESOLVED_ADDRESS`: through a declaration with a `commit`, an address without a
    pin names only an input or an output with one result, so neither an entry nor a case reads
    `lib.sw` unpinned; and no switch switches on a decision through one."""
    remote = repository(tmp_path / "lib", {"astra.yaml": LIB})
    commit = git(remote, "rev-parse", "HEAD").strip()
    root = variant(
        NAMES,
        (
            "inputs:\n",
            f'analyses:\n  lib: {{url: "{remote.as_uri()}", commit: "{commit}"}}\ninputs:\n',
        ),
    )
    root += added + "universes:\n  u1:\n    decisions: {decision1: a}\n"
    report = validated(tmp_path / "root", {"astra.yaml": root, "data/input1.csv": "1\n"})
    unresolved = [d for d in report.diagnostics if d.code == "UNRESOLVED_ADDRESS"]
    assert [(d.location.file, d.location.pointer) for d in unresolved] == [("astra.yaml", pointer)]
    assert (
        "`lib`, declared by `url` and `commit`, whose analysis is only read"
        in unresolved[0].message
    )
    assert says in unresolved[0].message
