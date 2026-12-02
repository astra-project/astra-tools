"""Which results a request requires (`api.requirements`), the request a runner makes by default
(`api.unread`), and `astra status` for a request: its marks, its last line and its exit code.

A request asks for results by id and for switches in a universe; U is the universes it names.
A result is required where it is asked for or a required result reads it, through the cases
taken and any pin; optional where a root of the request reaches it the same way, a root being
what nothing reads or names in a universe of U, or an output's one result that nothing reads or
names; and not required otherwise, as where it is off-branch: only cases not taken lead to it.

The stacks are the specification's fast/slow switch, asked for in three ways, and with evidence
citing a fit the switch doesn't take, built, for `astra status`; the same where two results
read one of `slow`'s, and one reads `slow.fit` pinned; one whose switch takes one output for
two options; the switches of `tests.test_switches`; and an analysis that reads another at a
commit.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra.cli import main
from tests.conftest import build, head, repository
from tests.test_resolve import LIB
from tests.test_switches import NESTED_FILES, RUNNING_FILES, variant
from tests.test_switches_resolve import TAKEN


def astra(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


def asked(top: Path, *request: str) -> tuple[list[str], list[str], list[str]]:
    """What the request requires of the analysis at `top`: its required, optional and not
    required results; by default, `unread`'s request."""
    analysis = api.resolve(top)
    needed = api.requirements(analysis, request or api.unread(analysis))
    every = [result.id for result in analysis.results]
    assert sorted((*needed.required, *needed.optional, *needed.not_required)) == sorted(every)
    return list(needed.required), list(needed.optional), list(needed.not_required)


FAST_SLOW = """\
spec_version: "0.1.0"
analyses:
  fast: {path: fast}
  slow: {path: slow}
decisions:
  decision1:
    options: {a: {}, b: {}}
switches:
  switch2:
    decision: decision1
    cases: {a: fast.fit, b: slow.fit}
outputs:
  summary:
    type: metric
    format: json
    inputs: [switch2]
    recipe:
      command: python summary.py '{inputs}' '{output}'
  extra:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python extra.py '{decisions.decision1}' '{output}'
universes:
  u1:
    decisions: {decision1: a, fast.decision5: x, slow.decision5: y}
  u2:
    derived_from: u1
    decisions: {decision1: b}
"""
"""The specification's fast/slow switch: `summary` reads `switch2`, which takes `fast.fit` in
`u1` and `slow.fit` in `u2`; `extra` reads nothing, and nothing reads it."""

FIT = """\
spec_version: "0.1.0"
decisions:
  decision5:
    options: {x: {}, y: {}}
outputs:
  fit:
    type: data
    format: json
    decisions: [decision5]
    recipe:
      command: python make.py '{decisions.decision5}' '{output}'
"""
"""`fast` and `slow`: each a `fit` of its own."""

FAST_SLOW_FILES = {"astra.yaml": FAST_SLOW, "fast/astra.yaml": FIT, "slow/astra.yaml": FIT}


@pytest.fixture(scope="module")
def fast_slow(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("fast_slow"), FAST_SLOW_FILES)


def test_what_three_requests_require_of_the_fast_slow_switch(fast_slow: Path) -> None:
    """Asking for `summary#u1` requires what `switch2` takes there, `fast.fit#u1`; leaves
    `extra#u1`, which nothing reads, optional; and `slow.fit#u1`, which only the case not taken
    names, is off-branch, as is all of `u2`, outside U. Asking for `slow.fit#u1` too makes it
    required, off-branch as it is. The default request asks for each `summary` and `extra`, so
    only the fits the switch doesn't take are not required."""
    assert asked(fast_slow, "summary#u1") == (
        ["fast.fit#u1", "summary#u1"],
        ["extra#u1"],
        ["slow.fit#u2", "summary#u2", "extra#u2", "fast.fit#u2", "slow.fit#u1"],
    )
    assert asked(fast_slow, "summary#u1", "slow.fit#u1") == (
        ["fast.fit#u1", "summary#u1", "slow.fit#u1"],
        ["extra#u1"],
        ["slow.fit#u2", "summary#u2", "extra#u2", "fast.fit#u2"],
    )
    assert api.unread(api.resolve(fast_slow)) == (
        "summary#u1",
        "summary#u2",
        "extra#u1",
        "extra#u2",
    )
    assert asked(fast_slow) == (
        ["fast.fit#u1", "summary#u1", "slow.fit#u2", "summary#u2", "extra#u1", "extra#u2"],
        [],
        ["fast.fit#u2", "slow.fit#u1"],
    )


def test_a_switch_asked_for_in_a_universe_asks_for_what_it_takes_there(fast_slow: Path) -> None:
    """`switches.switch2#u1` asks for `fast.fit#u1` and puts `u1` in U, so `summary#u1`, which
    nothing reads, is optional; and the requirements write as JSON, each list in the results'
    order."""
    needed = api.requirements(api.resolve(fast_slow), ["switches.switch2#u1"])
    assert needed.to_json() == {
        "required": ["fast.fit#u1"],
        "optional": ["summary#u1", "extra#u1"],
        "not_required": ["slow.fit#u2", "summary#u2", "extra#u2", "fast.fit#u2", "slow.fit#u1"],
    }


def test_a_switch_nothing_reads_is_in_the_default_request(tmp_path: Path) -> None:
    """`sw` of `TAKEN`, which nothing reads, is asked for in each universe, and every output a
    case names isn't: what it takes is required, and what only cases not taken name is
    off-branch."""
    top = repository(tmp_path, {"astra.yaml": TAKEN})
    assert api.unread(api.resolve(top)) == ("switches.sw#u1", "switches.sw#u2")
    assert asked(top) == (
        ["out_a#u1", "out_b#u2"],
        [],
        ["out_a#u2", "out_b#u1", "out_c#u1", "out_c#u2"],
    )


def test_a_switch_that_takes_an_input_requires_nothing(tmp_path: Path) -> None:
    """`outer` takes `input1` in `uc`: asking for it there puts `uc` in U and requires nothing,
    so `reader#uc`, which nothing reads, is optional. Asking for `reader#ub` requires `fit#w`,
    which `outer`'s pinned case takes there, in `w`, outside U; `fit#ub`, which only the case
    `outer` doesn't take leads to, through `inner`, is off-branch."""
    top = repository(tmp_path, NESTED_FILES)
    required, optional, _ = asked(top, "switches.outer#uc")
    assert (required, optional) == ([], ["reader#uc"])
    required, optional, not_required = asked(top, "reader#ub")
    assert (required, optional) == (["fit#w", "reader#ub"], [])
    assert "fit#ub" in not_required


SHARED = variant(
    FAST_SLOW,
    (
        "    decisions: [decision1]\n    recipe:\n      command: python extra.py",
        "    decisions: [decision1]\n    inputs: [slow.prep]\n    recipe:\n"
        "      command: python extra.py",
    ),
    (
        "universes:\n",
        "  compare:\n    type: metric\n    format: json\n    decisions: [decision1]\n"
        "    inputs: [slow.fit#u2]\n    recipe:\n      command: python compare.py '{output}'\n"
        "universes:\n",
    ),
)
"""The fast/slow switch, where `extra` reads `slow.prep`, which `slow.fit` reads too, and
`compare` reads `slow.fit` pinned in `u2`."""

SLOW = """\
spec_version: "0.1.0"
decisions:
  decision5:
    options: {x: {}, y: {}}
outputs:
  prep:
    type: data
    format: json
    decisions: [decision5]
    recipe:
      command: python prep.py '{decisions.decision5}' '{output}'
  fit:
    type: data
    format: json
    inputs: [prep]
    decisions: [decision5]
    recipe:
      command: python make.py '{inputs.prep}' '{decisions.decision5}' '{output}'
"""
"""`slow`, whose `fit` reads its `prep`."""


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {"astra.yaml": SHARED, "fast/astra.yaml": FIT, "slow/astra.yaml": SLOW}
    return repository(tmp_path_factory.mktemp("shared"), files)


def test_a_result_an_optional_one_reads_is_optional(shared: Path) -> None:
    """`slow.prep#u1` is read by `slow.fit#u1`, off-branch, and by `extra#u1`, which nothing
    reads: `extra#u1` reaches it without passing through a case not taken, so it is optional.
    So are `slow.fit#u2` and `slow.prep#u2`, though `u2` is outside U: `compare#u1`, which
    nothing reads, pins `slow.fit#u2`."""
    _, optional, not_required = asked(shared, "summary#u1")
    assert optional == ["slow.prep#u2", "slow.fit#u2", "slow.prep#u1", "extra#u1", "compare#u1"]
    assert "slow.fit#u1" in not_required


def test_a_pin_carries_required_into_a_universe_outside_the_request(shared: Path) -> None:
    """`compare#u1` reads `slow.fit#u2`, which reads `slow.prep#u2`: both are required, in `u2`,
    outside U, where every other result is not required."""
    assert asked(shared, "compare#u1") == (
        ["slow.prep#u2", "slow.fit#u2", "compare#u1"],
        ["fast.fit#u1", "summary#u1", "slow.prep#u1", "extra#u1"],
        ["summary#u2", "extra#u2", "compare#u2", "fast.fit#u2", "slow.fit#u1"],
    )


BOTH = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}, c: {}}
switches:
  sw:
    decision: d
    cases: {a: base, b: base, c: other}
outputs:
  base:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
  other:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
  reader:
    type: metric
    format: json
    inputs: [sw]
    recipe:
      command: python read.py '{inputs}' '{output}'
  extra:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
  report:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  notes:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {d: a}
  u2:
    decisions: {d: c}
"""
"""`sw` takes `base` for `a` and `b`, and `other` for `c`; `reader` reads it; `extra`, and
`report` and `notes`, each with one result, read nothing, and nothing reads them."""


@pytest.fixture(scope="module")
def both(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("both"), {"astra.yaml": BOTH})


def test_a_target_a_taken_case_and_one_not_taken_both_name_is_on_the_branch(both: Path) -> None:
    """In `u1`, `sw` takes `base` for `a`, and the case for `b`, not taken, names it too:
    `reader#u1`, which nothing reads, reaches it through the case taken, so it is optional;
    `other#u1`, which only the case for `c` names, is off-branch."""
    assert asked(both, "extra#u1") == (
        ["extra#u1"],
        ["base#u1", "reader#u1", "report", "notes"],
        ["base#u2", "other#u1", "other#u2", "reader#u2", "extra#u2"],
    )


def test_with_u_empty_an_outputs_one_result_that_nothing_reads_is_optional(both: Path) -> None:
    """Asking only for `report`, with one result, names no universe: `notes`, with one result,
    which nothing reads, is optional, and every result per universe is not required."""
    assert asked(both, "report") == (
        ["report"],
        ["notes"],
        ["base#u1", "base#u2", "other#u1", "other#u2", "reader#u1", "reader#u2"]
        + ["extra#u1", "extra#u2"],
    )


def test_an_item_that_names_nothing_is_a_value_error(tmp_path: Path) -> None:
    """`output6` has no result in `u2`, and `switch1` takes no case there: each is named."""
    analysis = api.resolve(repository(tmp_path, RUNNING_FILES))
    assert api.requirements(analysis, ["switches.switch1#u1"]).required == ("stage.output3#u1",)
    with pytest.raises(ValueError) as raised:
        api.requirements(analysis, ["output6#u1", "output6#u2", "switches.switch1#u2"])
    assert str(raised.value) == (
        "`output6#u2`, `switches.switch1#u2` name nothing: give a result's id, or a switch's ref "
        "and a universe where it takes a case"
    )


def lib_at_a_commit(tmp_path: Path, finding: str = "") -> Path:
    """A root that reads `lib`, its own top at a commit where it held `LIB`, pinned: `result`
    reads `lib.out#v1`, and nothing reads `lib.once`; with `finding` after."""
    top = repository(tmp_path, {"astra.yaml": LIB})
    root = (
        f'spec_version: "0.1.0"\nanalyses:\n  lib: {{path: ., commit: "{head(top)}"}}\n'
        "outputs:\n  result:\n    type: metric\n    format: json\n    inputs: [lib.out#v1]\n"
        "    recipe:\n      command: python make.py {inputs} '{output}'\n"
    )
    return repository(top, {"astra.yaml": root + finding})


def test_a_result_from_a_commit_is_asked_for_only_where_evidence_cites_it(tmp_path: Path) -> None:
    """The default request holds the results of the working tree that nothing reads, so not
    `lib:out#v1`, which `result` reads; `lib:once`, which nothing reads or cites, isn't a result.
    Evidence of the working tree that cites `lib:once` puts it in the request."""
    top = lib_at_a_commit(tmp_path / "unread")
    assert api.unread(api.resolve(top)) == ("result",)
    assert asked(top) == (["lib:out#v1", "result"], [], [])
    finding = (
        "findings:\n  once:\n    claim: once is cited.\n    evidence: [{artifact: lib.once}]\n"
    )
    top = lib_at_a_commit(tmp_path / "cited", finding)
    assert sorted(api.unread(api.resolve(top))) == ["lib:once", "result"]
    assert sorted(asked(top)[0]) == ["lib:once", "lib:out#v1", "result"]


# --- astra status for a request ---

CITING = FAST_SLOW + (
    "findings:\n  slow:\n    claim: slow.fit is cited.\n    evidence: [{artifact: slow.fit#u1}]\n"
)
"""The fast/slow switch, with evidence citing `slow.fit#u1`, which only the case `switch2`
doesn't take in `u1` names."""


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {**FAST_SLOW_FILES, "astra.yaml": CITING}
    top = repository(tmp_path_factory.mktemp("citing"), files)
    build(top)
    return top


@pytest.fixture
def citing(built: Path, tmp_path: Path) -> Path:
    """A copy of `built` of the test's own."""
    return Path(shutil.copytree(built, tmp_path / "citing", symlinks=True))


def test_evidence_citing_an_off_branch_result_puts_it_in_the_default_request(
    citing: Path,
) -> None:
    """`slow.fit#u1` is cited, so the default request asks for it, and it is required, though
    off-branch: only `fast.fit#u2` is not required."""
    assert api.unread(api.resolve(citing)) == (
        "summary#u1",
        "summary#u2",
        "extra#u1",
        "extra#u2",
        "slow.fit#u1",
    )
    _, optional, not_required = asked(citing)
    assert (optional, not_required) == ([], ["fast.fit#u2"])


def test_astra_status_marks_what_the_request_doesnt_require(citing: Path) -> None:
    """After a result's state and bytes, `optional` or `not required`; the last line counts
    them. A result that isn't required doesn't fail the check, missing as it is."""
    result = astra("status", str(citing))
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "fast.fit#u1  unchanged  present  fast/.astra/records/u1/fit.json.json"
    assert (
        "fast.fit#u2  unchanged  present  not required  fast/.astra/records/u2/fit.json.json"
        in lines
    )
    assert lines[-1] == (
        "8 result(s), 8 unchanged, 0 stale, 0 missing; 0 absent; 0 optional, 1 not required"
    )
    (citing / "fast" / ".astra" / "records" / "u2" / "fit.json.json").unlink()
    result = astra("status", str(citing))
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert "fast.fit#u2  missing  absent  not required  fast/.astra/records/u2/fit.json.json" in (
        lines
    )
    assert lines[-1] == (
        "8 result(s), 7 unchanged, 0 stale, 1 missing; 1 absent; 0 optional, 1 not required"
    )


def test_astra_status_for_a_request_counts_only_what_it_requires(citing: Path) -> None:
    """With `--for summary#u1`, `extra#u1` is optional and the rest not required. The evidence
    cites `slow.fit#u1`, which isn't required, so it doesn't count, missing as it is; without
    `--for` it is required, and fails the check. A result the request requires, missing,
    fails it."""
    (citing / "slow" / ".astra" / "records" / "u1" / "fit.json.json").unlink()
    result = astra("status", str(citing), "--for", "summary#u1")
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert "extra#u1  unchanged  present  optional  .astra/records/u1/extra.json.json" in lines
    assert "slow.fit#u1  missing  absent  not required  slow/.astra/records/u1/fit.json.json" in (
        lines
    )
    assert "findings.slow evidence 0  missing" in lines
    assert lines[-1] == (
        "8 result(s), 7 unchanged, 0 stale, 1 missing; 1 absent; 1 optional, 5 not required"
    )
    assert astra("status", str(citing)).exit_code == 1
    (citing / "fast" / ".astra" / "records" / "u1" / "fit.json.json").unlink()
    assert astra("status", str(citing), "--for", "summary#u1").exit_code == 1
    assert astra("status", str(citing), "--for", "extra#u1").exit_code == 0


GHOST = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  fit:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python fit.py '{output}'
  ghost:
    type: metric
    format: json
    inputs: [gate]
    recipe:
      command: python ghost.py '{inputs.gate}' '{output}'
switches:
  gate:
    decision: d
    cases: {b: fit}
universes:
  u1:
    decisions: {d: a}
findings:
  ghost:
    claim: ghost is cited.
    evidence: [{artifact: ghost}]
"""
"""`gate` takes no case in `u1`, the only universe, so `ghost` has no result, and the evidence
that cites it cites none."""


def test_evidence_that_cites_no_result_fails_astra_status_but_not_a_request(
    tmp_path: Path,
) -> None:
    """Evidence citing an output with no result is a sign of an incomplete astra.yaml: it fails
    the check by default, and doesn't count for `--for fit#u1`, which it has nothing to do
    with."""
    top = repository(tmp_path, {"astra.yaml": GHOST})
    build(top)
    assert astra("status", str(top)).exit_code == 1
    result = astra("status", str(top), "--for", "fit#u1")
    assert result.exit_code == 0, result.output


def test_astra_status_json_is_the_report_and_its_exit_code_follows_the_request(
    citing: Path,
) -> None:
    (citing / "slow" / ".astra" / "records" / "u1" / "fit.json.json").unlink()
    result = astra("status", str(citing), "--json", "--for", "summary#u1")
    assert result.exit_code == 0, result.output
    assert result.stdout == astra("status", str(citing), "--json").stdout
    assert astra("status", str(citing), "--json").exit_code == 1


def test_astra_status_for_what_names_nothing_is_a_usage_error(citing: Path) -> None:
    result = astra("status", str(citing), "--for", "summary#u3")
    assert result.exit_code == 2
    assert "Invalid value for '--for': `summary#u3` names nothing: give a result's id" in (
        result.output
    )
