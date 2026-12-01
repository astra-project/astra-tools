"""Switches in the resolved analysis, the view and the check: a result read through a switch
(Elements *takes*; Results *has a result*, *made from*, *Evidence*), the note on an output a
switch leaves with no result in a universe, each universe's selections, and what a switch makes
stale.

The model holds what a switch gives, for each result that reads it: what an entry that names one
reads, in the result's `inputs` and in its command; and the switch as written, among its
analysis's `switches`, with no result of its own.

The stacks are `tests.test_switches`' running example, its nested switches and its switch
between sub-analyses; a switch whose cases are each taken in one universe, or none; and one two
of whose options share a case, built as a runner builds it (`conftest.build`).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra.cli import main
from tests.conftest import build, by_url, owner, repository
from tests.test_switches import CHOOSING_FILES, NESTED_FILES, RUNNING_FILES, variant


def astra(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


def results(analysis: api.ResolvedAnalysis) -> set[tuple[str, str]]:
    """Each result: the key of its output's `astra.yaml`, and its address (Results)."""
    return {(owner(analysis, r).key, r.place.address) for r in analysis.results}


def result(analysis: api.ResolvedAnalysis, id_: str) -> api.Result:
    """The result whose id is `id_`."""
    (found,) = [r for r in analysis.results if r.id == id_]
    return found


def noted(analysis: api.ResolvedAnalysis, code: str) -> list[api.Diagnostic]:
    return [note for note in analysis.notes if note.code == code]


def selections(analysis: api.ResolvedAnalysis) -> dict[str, dict[str, str]]:
    """The selections of each of the analysis's universes, by the universe's ref."""
    return {universe.ref: dict(universe.selection) for universe in analysis.analyses[0].universes}


@pytest.fixture(scope="module")
def running(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("running"), RUNNING_FILES)


# --- C. the resolved analysis ---


def test_the_running_example_has_the_results_results_lists(running: Path) -> None:
    """Results: the results are `output2`'s, `output1`'s in `u1` and `u2`, `output6`'s in `u1`,
    `stage.output3`'s in `u1` and `u2`, and `upstream.output4`'s; `output6` has none in `u2`,
    where `switch1` has no case for `a`. Each is placed in the folder of its output's
    `astra.yaml`, and its id names that file's key."""
    analysis = api.resolve(running)
    assert results(analysis) == {
        ("", "output2"),
        ("", "output1#u1"),
        ("", "output1#u2"),
        ("", "output6#u1"),
        ("stage", "output3#u1"),
        ("stage", "output3#u2"),
        ("upstream", "output4"),
    }
    assert {r.id for r in analysis.results} == {
        "output2",
        "output1#u1",
        "output1#u2",
        "output6#u1",
        "stage:output3#u1",
        "stage:output3#u2",
        "upstream:output4",
    }
    assert result(analysis, "stage:output3#u1").place == api.Place(
        "output3#u1", "stage/.astra/records/u1/output3.csv.json", "stage/results/u1/output3.csv"
    )


def test_a_switch_is_no_output_of_the_model(running: Path) -> None:
    """Elements: a switch makes nothing, and the model holds it among its analysis's
    `switches`, never its `outputs`: `switch1` has no result."""
    analysis = api.resolve(running)
    root = analysis.analyses[0]
    assert [output.ref for output in root.outputs] == [
        "outputs.output1",
        "outputs.output2",
        "outputs.output6",
    ]
    assert [each.ref for each in root.switches] == ["switches.switch1"]
    assert "switches.switch1" not in {r.output for r in analysis.results}


def test_an_entry_naming_a_switch_reads_the_case_it_takes(running: Path) -> None:
    """Elements: where `decision1` selects `b`, `switch1` takes `stage.output3`, and
    `{inputs.switch1}` is the path of its result there. The entry is kept as written, and what
    it reads is the result of the case taken, as an entry that names an output reads that
    output's."""
    analysis = api.resolve(running)
    six = result(analysis, "output6#u1")
    assert six.inputs == (
        api.Source("switch1", "stage/results/u1/output3.csv", result="stage:output3#u1"),
    )
    assert six.command == (
        "python src/output6.py 'stage/results/u1/output3.csv' 'a' 'results/u1/output6.png'"
    )
    assert result(analysis, "output1#u1").inputs == (
        api.Source("input1", "data/input1.csv", input="inputs.input1"),
        api.Source("stage.output3", "stage/results/u1/output3.csv", result="stage:output3#u1"),
        api.Source("upstream.output4", "upstream/results/output4.csv", result="upstream:output4"),
    )


def test_an_output_a_switch_leaves_with_no_result_is_noted(running: Path) -> None:
    """The resolved analysis says which outputs have no result in which universe, and why: the
    switch with no case there, and the option its decision selects. A missing case breaks no
    rule, so it is a note."""
    analysis = api.resolve(running)
    (note,) = noted(analysis, "NO_RESULT")
    assert (note.level, note.location.file, note.location.pointer) == (
        "note",
        "astra.yaml",
        "/outputs/output6",
    )
    assert note.message == (
        "`output6` has no result in `u2`: `switch1` has no case there for `a`, the option its "
        "decision selects"
    )
    assert [r.id for r in analysis.results if r.output == "outputs.output6"] == ["output6#u1"]


@pytest.fixture(scope="module")
def nested(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("nested"), NESTED_FILES)


def test_nested_switches_read_through_each_case_they_take(nested: Path) -> None:
    """Elements: a case that names a switch nests the two, and reading the outer reads what the
    inner takes, in the universe the case is read in; a pinned case reads its target's result in
    its pin's universe; a case on an input reads the input's file. `fit`, which lists
    `decision2`, has a result in every universe, whether a switch takes it there or not."""
    analysis = api.resolve(nested)
    assert results(analysis) == {
        ("", f"{output}#{universe}")
        for output in ("fit", "reader")
        for universe in ("ua", "ub", "uc", "w")
    }
    reads = {
        found.id: (found.inputs, found.command)
        for found in analysis.results
        if found.output == "outputs.reader"
    }
    assert reads == {
        "reader#ua": (
            (api.Source("outer", "results/ua/fit.json", result="fit#ua"),),
            "python read.py 'results/ua/fit.json' 'results/ua/reader.csv'",
        ),
        "reader#ub": (
            (api.Source("outer", "results/w/fit.json", result="fit#w"),),
            "python read.py 'results/w/fit.json' 'results/ub/reader.csv'",
        ),
        "reader#uc": (
            (api.Source("outer", "data/input1.csv", input="inputs.input1"),),
            "python read.py 'data/input1.csv' 'results/uc/reader.csv'",
        ),
        "reader#w": (
            (api.Source("outer", "data/input1.csv", input="inputs.input1"),),
            "python read.py 'data/input1.csv' 'results/w/reader.csv'",
        ),
    }
    root = analysis.analyses[0]
    assert [output.ref for output in root.outputs] == ["outputs.fit", "outputs.reader"]
    assert [each.ref for each in root.switches] == ["switches.inner", "switches.outer"]


def test_a_universe_selects_every_decision_a_nested_switchs_too(nested: Path) -> None:
    """Elements: a universe selects an option for every decision of the analysis, the decision of
    a switch that its universe doesn't take included."""
    assert selections(api.resolve(nested)) == {
        "universes.ua": {"decisions.decision1": "a", "decisions.decision2": "x"},
        "universes.ub": {"decisions.decision1": "b", "decisions.decision2": "x"},
        "universes.uc": {"decisions.decision1": "c", "decisions.decision2": "x"},
        "universes.w": {"decisions.decision1": "a", "decisions.decision2": "y"},
    }


TAKEN = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}, c: {}}
outputs:
  out_a:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
  out_b:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
  out_c:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
switches:
  sw:
    decision: decision1
    cases: {a: out_a, b: out_b, c: out_c}
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}
findings:
  finding1:
    claim: c is reported.
    evidence:
      - artifact: out_c
"""
"""`sw`, which nothing reads, takes `out_a` in `u1` and `out_b` in `u2`; no universe selects
`c`."""


def test_an_output_a_case_names_has_its_results_whatever_the_switch_takes(tmp_path: Path) -> None:
    """Results: an output has results per universe where it lists decisions, and a result in each
    universe where what it reads has one; which switch takes it, if any, is no part of that.
    `out_c`, which no universe's `sw` takes, has its results, and the evidence citing it cites
    both, by the universe each is in; no output is noted."""
    analysis = api.resolve(repository(tmp_path, {"astra.yaml": TAKEN}))
    assert results(analysis) == {
        ("", f"{output}#{universe}")
        for output in ("out_a", "out_b", "out_c")
        for universe in ("u1", "u2")
    }
    assert noted(analysis, "NO_RESULT") == []
    ((evidence,),) = [finding.evidence for finding in analysis.analyses[0].findings]
    assert (evidence.cites, evidence.output) == (("out_c#u1", "out_c#u2"), "outputs.out_c")
    assert evidence.bindings == (
        api.EvidenceBinding("universes.u1", "out_c#u1"),
        api.EvidenceBinding("universes.u2", "out_c#u2"),
    )


@pytest.fixture(scope="module")
def choosing(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("choosing"), CHOOSING_FILES)


def test_a_switch_between_sub_analyses_reads_the_one_it_takes(choosing: Path) -> None:
    """Elements: a switch can choose between analyses. Both `fit`s have a result in every
    universe, and `model` picks which one is read: `refined` reads `fast.fit` in `q` and
    `slow.fit` in `c`; in `m`, `model` has no case for `manual`, so `refined` has no result
    there, which is noted. `report` and `tools.helper` have one result each, and `tools.unused`,
    which nothing reads, one in each universe."""
    analysis = api.resolve(choosing)
    assert results(analysis) == {
        ("", "refined#q"),
        ("", "refined#c"),
        ("", "report"),
        *(("fast", f"fit#{u}") for u in ("q", "c", "m")),
        *(("slow", f"fit#{u}") for u in ("q", "c", "m")),
        *(("tools", f"unused#{u}") for u in ("q", "c", "m")),
        ("tools", "helper"),
    }
    assert [r.id for r in analysis.results if r.output == "outputs.refined"] == [
        "refined#q",
        "refined#c",
    ]
    refined = result(analysis, "refined#q")
    assert refined.inputs == (
        api.Source("model", "fast/results/q/fit.csv", result="fast:fit#q"),
        api.Source("tools.helper", "tools/results/helper.csv", result="tools:helper"),
    )
    assert refined.command == (
        "python refine.py fast/results/q/fit.csv tools/results/helper.csv flat "
        "results/q/refined.csv"
    )
    assert result(analysis, "refined#c").inputs[0] == api.Source(
        "model", "slow/results/c/fit.csv", result="slow:fit#c"
    )
    (note,) = noted(analysis, "NO_RESULT")
    assert note.location.pointer == "/outputs/refined"
    assert note.message == (
        "`refined` has no result in `m`: `model` has no case there for `manual`, the option its "
        "decision selects"
    )
    every = {
        "decisions.prior": "flat",
        "fast.decisions.decision5": "x",
        "slow.decisions.decision5": "y",
        "tools.decisions.decision6": "p",
    }
    assert selections(analysis) == {
        "universes.q": {"decisions.method": "quick", **every},
        "universes.c": {"decisions.method": "careful", **every},
        "universes.m": {"decisions.method": "manual", **every},
    }


GAP = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  base:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  reader:
    type: metric
    format: json
    inputs: [gap]
    recipe:
      command: python read.py '{inputs.gap}' '{output}'
switches:
  gap:
    decision: decision1
    cases: {b: base}
universes:
  u1:
    decisions: {decision1: a}
"""
"""`gap` takes nothing in `u1`, the analysis's only universe, so `reader` has a result in
none."""


def test_an_output_with_a_result_in_none_of_the_universes_has_no_status(tmp_path: Path) -> None:
    """Results *has a result*: `reader` reads `gap` without a pin, and `gap` has no case for
    `a`, so `reader` has no result, which is noted, and a check has no status to give it;
    `base`, which only a case of `gap` names, has its one result, whatever `gap` takes."""
    top = repository(tmp_path, {"astra.yaml": GAP})
    analysis = api.resolve(top)
    assert results(analysis) == {("", "base")}
    (note,) = noted(analysis, "NO_RESULT")
    assert (note.location.pointer, note.message) == (
        "/outputs/reader",
        "`reader` has no result in `u1`: `gap` has no case there for `a`, the option its decision "
        "selects",
    )
    report = api.status(top)
    assert ({id_: s.state for id_, s in report.statuses.items()}, report.evidence) == (
        {"base": "missing"},
        (),
    )


def test_an_output_reading_a_switch_in_an_analysis_with_no_universes_is_noted(
    tmp_path: Path,
) -> None:
    """Elements: an output that reads a switch without a pin has results per universe, so in an
    analysis with no universes it has none, which is noted."""
    text = variant(GAP, ("universes:\n  u1:\n    decisions: {decision1: a}\n", ""))
    analysis = api.resolve(repository(tmp_path, {"astra.yaml": text}))
    assert results(analysis) == {("", "base")}
    (note,) = noted(analysis, "NO_RESULT")
    assert (note.location.pointer, note.message) == (
        "/outputs/reader",
        "`reader` has results per universe, and the analysis has no universes: it has no result",
    )


ROOTED = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}, c: {}}
  decision2:
    options: {x: {}, y: {}}
outputs:
  base:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
switches:
  gap:
    decision: decision1
    cases: {b: base, c: inner}
  inner:
    decision: decision2
    cases: {x: base}
universes:
  u1:
    decisions: {decision1: a, decision2: x}
  u2:
    decisions: {decision1: b, decision2: x}
  u3:
    decisions: {decision1: c, decision2: y}
"""
"""`gap`, which nothing reads, takes nothing in `u1` and, through `inner`, nothing in `u3`."""


def test_a_switch_that_takes_nothing_is_no_result_to_note(tmp_path: Path) -> None:
    """Elements: a switch makes nothing, so one that nothing reads and that takes no case in a
    universe gets no note: only an output has results. `base` has its one result."""
    analysis = api.resolve(repository(tmp_path, {"astra.yaml": ROOTED}))
    assert results(analysis) == {("", "base")}
    assert analysis.notes == ()


# --- D. the view ---


def test_a_universes_selection_holds_every_decision(running: Path) -> None:
    """Elements: `u2` takes `u1`'s selections and changes `decision1`, so it selects `a` for
    `decision3` too, though `output6`, which lists it, has no result there: `switch1` takes
    nothing."""
    analysis = api.resolve(running)
    assert selections(analysis) == {
        "universes.u1": {
            "decisions.decision1": "b",
            "decisions.decision3": "a",
            "stage.decisions.decision2": "b",
        },
        "universes.u2": {
            "decisions.decision1": "a",
            "decisions.decision3": "a",
            "stage.decisions.decision2": "b",
        },
    }
    assert {r.id for r in analysis.results if r.universe == "universes.u2"} == {
        "output1#u2",
        "stage:output3#u2",
    }
    assert {r.id for r in analysis.results if r.universe == "universes.u1"} == {
        "output1#u1",
        "stage:output3#u1",
        "output6#u1",
    }


def test_astra_view_shows_what_each_entry_reads_through_a_switch(running: Path) -> None:
    """`astra view` shows a universe's selections and its results. In `u2`, where `switch1`
    takes nothing, there is no `output6`; in `u1`, `output6`'s `switch1` reads `stage.output3`'s
    result there."""
    two = astra("view", "u2", str(running))
    assert two.exit_code == 0
    lines = two.stdout.splitlines()
    assert lines[:4] == [
        "universe u2",
        "  decisions.decision1 = a",
        "  decisions.decision3 = a",
        "  stage.decisions.decision2 = b",
    ]
    assert not any("output6" in line for line in lines)
    one = astra("view", "u1", str(running))
    assert one.exit_code == 0
    lines = one.stdout.splitlines()
    assert "  decisions.decision3 = a" in lines
    at = lines.index("output6#u1  results/u1/output6.png")
    assert lines[at + 1] == "  switch1 reads stage:output3#u1"


# --- E. the check ---

CHECKED = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}, c: {}}
outputs:
  base:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  other:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  reader:
    type: metric
    format: json
    inputs: [sw]
    recipe:
      command: python read.py '{inputs.sw}' '{output}'
switches:
  sw:
    decision: decision1
    cases: {a: base, b: base, c: other}
universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: c}
findings:
  finding1:
    claim: The reader reads the case the switch takes.
    evidence:
      - artifact: reader
"""
"""`a` and `b` share `sw`'s case `base`; `reader` reads `base` in `u1` and `other` in `u2`, and
the evidence cites `reader`, the output that reads `sw`."""

UNCHANGED = {
    "base": ("unchanged", "present"),
    "other": ("unchanged", "present"),
    "reader#u1": ("unchanged", "present"),
    "reader#u2": ("unchanged", "present"),
}


def statuses(report: api.StatusReport) -> dict[str, tuple[str, str | None]]:
    """Each result's id, and its record's and bytes' statuses."""
    return {
        id_: (status.state, status.bytes.state if status.bytes else None)
        for id_, status in report.statuses.items()
    }


def broken(report: api.StatusReport, id_: str) -> list[tuple[str, str]]:
    """Each rule the result `id_` itself breaks: its code, and its level."""
    return [(diagnostic.code, diagnostic.level) for diagnostic in report.statuses[id_].why]


def messages(report: api.StatusReport, id_: str) -> list[str]:
    return [diagnostic.message for diagnostic in report.statuses[id_].why]


def cited(
    resolved: api.ResolvedAnalysis, report: api.StatusReport
) -> dict[str, tuple[tuple[str, ...] | None, str]]:
    """Each evidence of the analysis's findings that cites an output: the insight it backs, the
    results it cites, as the model gives them, and its status."""
    cites = {
        (finding.ref, index): evidence.cites
        for finding in resolved.analyses[0].findings
        for index, evidence in enumerate(finding.evidence)
    }
    return {e.insight: (cites[e.insight, e.index], e.state) for e in report.evidence}


@pytest.fixture(scope="module")
def committed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`CHECKED`, built from its commit with the same bytes for every result, its records and
    bytes then committed."""
    top = repository(tmp_path_factory.mktemp("checked"), {"astra.yaml": CHECKED})
    build(top, made=lambda _: b"same\n")
    return repository(top, {})


@pytest.fixture
def checked(committed: Path, tmp_path: Path) -> Path:
    """A copy of `committed` of the test's own."""
    return Path(shutil.copytree(committed, tmp_path / "checked", symlinks=True))


def test_results_read_through_a_switch_are_unchanged_where_nothing_changed(checked: Path) -> None:
    report = api.status(checked)
    assert statuses(report) == UNCHANGED
    assert [(e.insight, e.index, e.state, e.why) for e in report.evidence] == [
        ("findings.finding1", 0, "unchanged", ())
    ]
    assert all(
        status.why == () and status.stale_inputs == () for status in report.statuses.values()
    )
    assert astra("status", str(checked)).exit_code == 0


def test_another_option_selected_for_a_switchs_decision_makes_its_reader_stale(
    checked: Path,
) -> None:
    """Results *made from*: for each switch it reads through, the decision it switches on and
    the option selected for it where it is read, whatever bytes result. `u1` selects `b`,
    whose case is `base` too: `reader` in `u1` reads the same result, and is stale in itself,
    not through what it reads."""
    (checked / "astra.yaml").write_text(
        variant(CHECKED, ("{decision1: a}", "{decision1: b}")), "utf-8"
    )
    report = api.status(checked)
    assert statuses(report) == {**UNCHANGED, "reader#u1": ("stale", "present")}
    assert broken(report, "reader#u1") == [("STALE_RESULT", "error")]
    (message,) = messages(report, "reader#u1")
    assert message.startswith(
        "`sw` switches on `decision1`, which selects `b` in `u1`, where it selected `a` at "
    )
    assert report.statuses["reader#u1"].stale_inputs == ()
    assert result(api.resolve(checked), "reader#u1").inputs == (
        api.Source("sw", "results/base.json", result="base"),
    )


def test_another_case_taken_makes_its_reader_stale(checked: Path) -> None:
    """Results *made from*: the case a switch takes, whatever bytes result. `sw`'s case for `a`
    becomes `other`, which has `base`'s bytes; `base`, which no universe's `sw` now takes, keeps
    its one result."""
    text = variant(CHECKED, ("{a: base, b: base, c: other}", "{a: other, b: base, c: other}"))
    (checked / "astra.yaml").write_text(text, "utf-8")
    report = api.status(checked)
    assert statuses(report) == {**UNCHANGED, "reader#u1": ("stale", "present")}
    assert broken(report, "reader#u1") == [("STALE_RESULT", "error")]
    (message,) = messages(report, "reader#u1")
    assert message.startswith("`sw`'s case for `a` is `other`, where it was `base` at ")
    assert report.statuses["reader#u1"].stale_inputs == ()


def test_a_result_read_through_a_switch_that_isnt_unchanged_makes_its_reader_stale(
    checked: Path,
) -> None:
    """Results *made from*: `reader` in `u2` reads `other` through `sw`. With `other`'s record
    gone, it is stale only through what it reads: by the entry as written, the switch's, and
    with no rule it breaks itself."""
    (checked / ".astra" / "records" / "other.json.json").unlink()
    report = api.status(checked)
    assert statuses(report) == {
        **UNCHANGED,
        "other": ("missing", "absent"),
        "reader#u2": ("stale", "present"),
    }
    assert broken(report, "other") == [("MISSING_RECORD", "error")]
    assert (report.statuses["reader#u2"].why, report.statuses["reader#u2"].stale_inputs) == (
        (),
        ("sw",),
    )
    assert astra("status", str(checked)).exit_code == 1


def test_evidence_citing_what_reads_a_switch_cites_its_result_in_each_universe(
    checked: Path,
) -> None:
    """Results *Evidence*: citing without a pin an output with results per universe, here the
    one that reads `sw`, it cites its results in each of the analysis's universes, and gets the
    worst of their statuses."""
    report = api.status(checked)
    resolved = api.resolve(checked)
    assert resolved.analyses[0].findings[0].evidence[0].artifact == "reader"
    assert cited(resolved, report) == {
        "findings.finding1": (("reader#u1", "reader#u2"), "unchanged")
    }
    (checked / ".astra" / "records" / "other.json.json").unlink()
    report = api.status(checked)
    assert cited(api.resolve(checked), report) == {
        "findings.finding1": (("reader#u1", "reader#u2"), "stale")
    }
    (evidence,) = report.evidence
    assert [(d.code, d.level, d.location.file, d.location.pointer) for d in evidence.why] == [
        ("STALE_EVIDENCE", "error", "astra.yaml", "/findings/finding1/evidence/0/artifact")
    ]


def test_evidence_citing_an_output_with_no_result_is_missing(checked: Path) -> None:
    """Results *Evidence*: none means `missing`. `gapped` reads `gap`, which has a case for `b`
    only, which no universe selects, so it has no result to cite."""
    text = variant(
        CHECKED,
        ("switches:\n", "switches:\n  gap:\n    decision: decision1\n    cases: {b: base}\n"),
        (
            "  reader:\n",
            "  gapped:\n    type: metric\n    format: json\n    inputs: [gap]\n"
            "    recipe:\n      command: python read.py '{inputs.gap}' '{output}'\n  reader:\n",
        ),
    ) + ("  finding2:\n    claim: The gap is cited.\n    evidence:\n      - artifact: gapped\n")
    (checked / "astra.yaml").write_text(text, "utf-8")
    report = api.status(checked)
    resolved = api.resolve(checked)
    evidence = resolved.analyses[0].findings[1].evidence[0]
    assert (evidence.artifact, evidence.cites) == ("gapped", ())
    assert resolved.to_json()["analyses"][0]["findings"][1]["evidence"][0] == {
        "artifact": "gapped",
        "output": "outputs.gapped",
        "cites": [],
        "bindings": [{"universe": "universes.u1"}, {"universe": "universes.u2"}],
    }
    assert cited(resolved, report) == {
        "findings.finding1": (("reader#u1", "reader#u2"), "unchanged"),
        "findings.finding2": ((), "missing"),
    }
    assert statuses(report) == UNCHANGED


def test_the_model_keeps_each_switch_and_what_reads_it_as_written(tmp_path: Path) -> None:
    """The model keeps each switch as written, with every case, by option, resolved to what it
    names, and each output's `inputs` as written, an entry naming a switch too; and evidence
    keeps what it cites in each universe."""
    analysis = api.resolve(repository(tmp_path, {"astra.yaml": CHECKED}))
    root = analysis.analyses[0]
    (evidence,) = root.findings[0].evidence
    assert evidence.output == "outputs.reader"
    assert evidence.bindings == (
        api.EvidenceBinding("universes.u1", "reader#u1"),
        api.EvidenceBinding("universes.u2", "reader#u2"),
    )
    assert root.switches == (
        api.Switch(
            "switches.sw",
            "decisions.decision1",
            {
                "a": api.AuthoredReference("base", "outputs.base"),
                "b": api.AuthoredReference("base", "outputs.base"),
                "c": api.AuthoredReference("other", "outputs.other"),
            },
        ),
    )
    assert root.outputs[-1].inputs == (api.AuthoredReference("sw", "switches.sw"),)


def test_switches_and_bindings_of_an_analysis_from_a_commit_are_kept(tmp_path: Path) -> None:
    """An analysis read at a commit has no result unless the analysis reads one, but the model
    keeps its switches, its outputs' `inputs` and its evidence, pinned evidence bound to the
    universe its pin names at that commit, with no result it cites."""
    root = 'spec_version: "0.1.0"\nanalyses: {child: %s}\n'
    files = {"astra.yaml": root % by_url(tmp_path / "child", {"astra.yaml": CHECKED})}
    analysis = api.resolve(repository(tmp_path / "root", files))
    assert analysis.results == ()
    child = analysis.analyses[1]
    assert child.switches and child.outputs[-1].inputs
    pinned = {"astra.yaml": CHECKED.replace("artifact: reader", "artifact: reader#u1")}
    (tmp_path / "root/astra.yaml").write_text(root % by_url(tmp_path / "child", pinned))
    child = api.resolve(tmp_path / "root").analyses[1]
    (evidence,) = child.findings[0].evidence
    assert (evidence.output, evidence.cites) == ("child.outputs.reader", ())
    assert evidence.bindings == (api.EvidenceBinding("child.universes.u1"),)


def test_the_model_keeps_pins_by_the_universe_they_name(running: Path, tmp_path: Path) -> None:
    """A pin names a universe of the analysis at the top of the repository its element is read
    from: the analysis's own, or that of an analysis read at a commit, as its ref says."""
    root = api.resolve(running).analyses[0]
    output = next(output for output in root.outputs if output.ref == "outputs.output2")
    assert output.inputs == (
        api.AuthoredReference("output1#u1", "outputs.output1", "universes.u1"),
        api.AuthoredReference("output1#u2", "outputs.output1", "universes.u2"),
    )
    text = (
        'spec_version: "0.1.0"\nanalyses: {child: %s}\noutputs:\n  compared:\n'
        "    type: table\n    format: csv\n    inputs: [child.reader#u2]\n"
        "    recipe:\n      command: python make.py {inputs} '{output}'\n"
    )
    files = {"astra.yaml": text % by_url(tmp_path / "child", {"astra.yaml": CHECKED})}
    analysis = api.resolve(repository(tmp_path / "root", files))
    (output,) = analysis.analyses[0].outputs
    assert output.inputs == (
        api.AuthoredReference("child.reader#u2", "child.outputs.reader", "child.universes.u2"),
    )
    compared = result(analysis, "compared")
    read = result(analysis, "child:reader#u2")
    assert compared.inputs == (
        api.Source(
            "child.reader#u2",
            "results/u2/reader.json",
            result="child:reader#u2",
            commit=read.commit,
        ),
    )
    assert (read.commit is not None, read.command, read.inputs) == (
        True,
        None,
        (api.Source("sw", "results/other.json", result="child:other", commit=read.commit),),
    )
