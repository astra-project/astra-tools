"""Binding: every `astra.yaml` of the stack read once, by its identity, from the analysis at the
top of the tree read; each declaration's outcome; and each address resolved through its chain
of declarations."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra._internal.analysis.stack import Element, Identity, Resolution, Stack, bind
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from astra.model.diagnostic import Diagnostic
from tests.conftest import MINIMAL, git, head, repository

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
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: python make.py '{output}'
"""
"""The sub-analysis `sub`, which declares its parent with `..`."""


def root(analyses: str, inputs: str | None = None) -> str:
    """An analysis that declares `analyses` (a flow map), and whose output reads `inputs` (a
    flow list) if given."""
    reads = "" if inputs is None else f"    inputs: {inputs}\n"
    return f"""\
spec_version: "0.1.0"
analyses: {analyses}
decisions:
  decision1:
    options: {{a: {{}}, b: {{}}}}
outputs:
  output2:
    type: table
    format: csv
{reads}    recipe:
      command: python make.py '{{output}}'
"""


def bound(top: Path) -> tuple[Stack | None, tuple[Diagnostic, ...]]:
    return bind(WorktreeReader(top, Repository(top)))


def stack(top: Path) -> Stack:
    found, diagnostics = bound(top)
    assert found is not None, diagnostics
    return found


def resolution(stack: Stack, written: str) -> Resolution:
    (found,) = [r for r in stack.resolutions if r.written == written]
    return found


# --- Identity: one analysis, however it is declared ---


def test_each_analysis_is_read_once_by_its_identity(tmp_path: Path) -> None:
    """`sub`, `./sub/` and `x/../sub` reach one
    folder of the working tree, and `sub`'s `..` leads back to the analysis."""
    analyses = "{sub: {path: sub}, again: {path: ./sub/}, round: {path: x/../sub}}"
    top = repository(tmp_path, {"astra.yaml": root(analyses), "sub/astra.yaml": SUB})
    found = stack(top)
    assert list(found.analyses) == [Identity(""), Identity("sub")]
    reached = {d.id: d.reached for d in found.analyses[Identity("")].declarations.values()}
    assert reached == {"sub": Identity("sub"), "again": Identity("sub"), "round": Identity("sub")}
    assert found.analyses[Identity("sub")].declarations["parent"].reached == Identity("")


def test_an_identity_is_a_folder_from_the_top_of_the_repository(tmp_path: Path) -> None:
    """The analysis is the `astra.yaml` at the top; a sub-analysis is known by its folder from
    there, read in the same tree, and each file is named from there. Its top is the analysis at
    the top of the repository it is read in, in the same tree."""
    files = {
        "astra.yaml": root("{stage: {path: stage}}"),
        "stage/astra.yaml": root("{sub: {path: ../sub}}"),
        "sub/astra.yaml": SUB,
    }
    found = stack(repository(tmp_path, files))
    assert found.root == Identity("")
    assert [member.file for member in found.analyses.values()] == [
        "astra.yaml",
        "stage/astra.yaml",
        "sub/astra.yaml",
    ]
    assert found.analyses[Identity("sub")].declarations["parent"].reached == Identity("")
    assert Identity("sub").top == Identity("")
    assert Identity("stage/inner", "c" * 40).top == Identity("", "c" * 40)


def test_self_names_the_analysis_itself(tmp_path: Path) -> None:
    """`self: {path: .}` leads back to the declaring analysis's own folder."""
    top = repository(tmp_path, {"astra.yaml": root("{self: {path: .}}")})
    found = stack(top)
    assert list(found.analyses) == [Identity("")]
    assert found.analyses[Identity("")].declarations["self"].reached == Identity("")


# --- What each declaration reached ---


@pytest.mark.parametrize(
    ("path", "outcome"),
    [
        ("sub", "reached"),
        ("..", "outside"),
        ("sub/../..", "outside"),
        ("nothere", "missing"),
        ("empty", "missing"),
        ("linked", "missing"),
        ("aliased", "missing"),
    ],
)
def test_a_declaration_by_path_reaches_an_analysis_or_says_why_not(
    tmp_path: Path, path: str, outcome: str
) -> None:
    """Above the top, nothing; a folder with no astra.yaml file, or one reached through a
    symlink, nothing."""
    top = repository(
        tmp_path,
        {"astra.yaml": root(f"{{it: {{path: '{path}'}}}}"), "sub/astra.yaml": SUB, "empty/x": ""},
    )
    (top / "linked").symlink_to("sub")
    (top / "aliased").mkdir()
    (top / "aliased" / "astra.yaml").symlink_to("../sub/astra.yaml")
    assert stack(top).analyses[Identity("")].declarations["it"].outcome == outcome


def test_a_path_into_another_repository_reaches_nothing(tmp_path: Path) -> None:
    """A submodule, a folder through it, and a repository of its own in the working tree are
    the top of another repository: a declaration by `path` stays in its own."""
    library = repository(tmp_path / "library", {"astra.yaml": MINIMAL, "inner/astra.yaml": MINIMAL})
    analyses = "{library: {path: library}, inner: {path: library/inner}, own: {path: own}}"
    top = repository(tmp_path / "repo", {"astra.yaml": root(analyses)})
    git(top, "submodule", "--quiet", "add", str(library), "library")
    repository(top, {})
    repository(top / "own", {"astra.yaml": MINIMAL})
    declarations = stack(top).analyses[Identity("")].declarations.values()
    assert {d.id: (d.outcome, d.folder) for d in declarations} == {
        "library": ("outside", "library"),
        "inner": ("outside", "library/inner"),
        "own": ("outside", "own"),
    }


def test_a_declaration_with_a_commit_reaches_the_top_of_its_repository(tmp_path: Path) -> None:
    """With a `commit`, a declaration names the analysis at the top of the repository, read at
    that commit, and its sub-analyses are reached through it; a folder below the top reaches
    nothing."""
    top = repository(tmp_path, {"astra.yaml": root("{sub: {path: sub}}"), "sub/astra.yaml": SUB})
    commit = head(top)
    analyses = (
        f"{{previous: {{path: ., commit: '{commit}'}}, early: {{path: sub, commit: '{commit}'}}}}"
    )
    found = stack(repository(top, {"astra.yaml": root(analyses)}))
    declarations = found.analyses[Identity("")].declarations
    assert declarations["previous"].reached == Identity("", commit)
    assert (declarations["early"].outcome, declarations["early"].reached) == ("missing", None)
    assert list(found.analyses) == [Identity(""), Identity("", commit), Identity("sub", commit)]
    assert found.analyses[Identity("sub", commit)].declarations["parent"].reached == Identity(
        "", commit
    )


def test_a_commit_that_cant_be_got_leaves_its_analysis_undetermined(tmp_path: Path) -> None:
    """A commit the repository hasn't, and one no remote gives; nothing
    through them is resolved."""
    commit = "0" * 40
    previous = f"{{path: ., commit: '{commit}'}}"
    up = f"{{url: 'file:///nowhere/r.git', commit: '{commit}'}}"
    analyses = f"{{previous: {previous}, up: {up}}}"
    top = repository(tmp_path, {"astra.yaml": root(analyses, "[up.output1#u1]")})
    found = stack(top)
    outcomes = {d.id: d.outcome for d in found.analyses[Identity("")].declarations.values()}
    assert outcomes == {"previous": "absent", "up": "unreachable"}
    assert resolution(found, "up.output1#u1").undetermined


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (SUB + "name: x\n", "UNKNOWN_FIELD"),
        (SUB.replace("0.1.0", "0.2.0"), "UNSUPPORTED_SPEC_VERSION"),
        (SUB + "outputs: {}\n", "INVALID_SYNTAX"),
    ],
)
def test_an_invalid_file_is_reported_and_its_analysis_is_undetermined(
    tmp_path: Path, text: str, code: str
) -> None:
    """A declared file that breaks a parse or schema rule, or
    UNSUPPORTED_SPEC_VERSION, is reported in its own file, and its declarations aren't
    followed: `sub`'s `..` isn't read."""
    top = repository(
        tmp_path,
        {"astra.yaml": root("{sub: {path: sub}}", "[sub.output1]"), "sub/astra.yaml": text},
    )
    found, diagnostics = bound(top)
    assert [(d.code, d.location.file) for d in diagnostics] == [(code, "sub/astra.yaml")]
    assert found is not None
    assert found.analyses[Identity("sub")].analysis is None
    assert found.analyses[Identity("sub")].declarations == {}
    assert found.analyses[Identity("")].declarations["sub"].outcome == "invalid"
    assert resolution(found, "sub.output1").undetermined


def test_an_invalid_root_gives_no_stack(tmp_path: Path) -> None:
    top = repository(tmp_path, {"astra.yaml": MINIMAL + "name: x\n"})
    found, diagnostics = bound(top)
    assert (found, [d.code for d in diagnostics]) == (None, ["UNKNOWN_FIELD"])


# --- Addresses: each resolved through its chain of declarations ---


def test_an_address_resolves_through_its_chain_to_an_element(tmp_path: Path) -> None:
    """In the analysis's file, `sub.output1` is the output `output1` of the `astra.yaml` in the
    folder `sub`, through the chain `sub`."""
    top = repository(
        tmp_path, {"astra.yaml": root("{sub: {path: sub}}", "[sub.output1]"), "sub/astra.yaml": SUB}
    )
    found = resolution(stack(top), "sub.output1")
    assert found.element == Element(Identity("sub"), "output", "output1")
    assert [(d.owner, d.id) for d in found.chain] == [(Identity(""), "sub")]
    assert (found.field, found.pointer, found.undetermined) == (
        "inputs",
        ("outputs", "output2", "inputs", 0),
        False,
    )


def test_two_spellings_resolve_to_one_element(tmp_path: Path) -> None:
    """`again.output1` and `sub.output1` are one
    output; and `sub.parent.decision1`, through `..`, is the analysis's own `decision1`."""
    text = root("{sub: {path: sub}, again: {path: sub}}", "[sub.output1, again.output1]").replace(
        "    inputs:", "    decisions: [decision1, sub.parent.decision1]\n    inputs:"
    )
    top = repository(tmp_path, {"astra.yaml": text, "sub/astra.yaml": SUB})
    found = stack(top)
    assert resolution(found, "sub.output1").element == resolution(found, "again.output1").element
    assert resolution(found, "sub.parent.decision1").element == Element(
        Identity(""), "decision", "decision1"
    )
    assert len(resolution(found, "sub.parent.decision1").chain) == 2


def test_an_address_that_names_nothing_resolves_to_nothing(tmp_path: Path) -> None:
    top = repository(
        tmp_path,
        {
            "astra.yaml": root(
                "{sub: {path: sub}}", "[sub.output9, nothere.output1, sub.decision1]"
            ),
            "sub/astra.yaml": SUB,
        },
    )
    found = stack(top)
    for written, chain in (("sub.output9", 1), ("nothere.output1", 0), ("sub.decision1", 1)):
        assert (resolution(found, written).element, len(resolution(found, written).chain)) == (
            None,
            chain,
        )
        assert not resolution(found, written).undetermined


def test_every_address_field_is_resolved(tmp_path: Path) -> None:
    """Each field `UNRESOLVED_ADDRESS` judges: Output.inputs, Output.decisions, a switch's
    `decision` and its cases, each keyed by an option and maybe pinned, the keys of
    Universe.decisions, and Evidence.artifact, which names an output and never a switch."""
    text = """\
spec_version: "0.1.0"
analyses:
  sub: {path: sub}
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, sub.output1#u1]
    decisions: [decision1]
    recipe:
      command: python make.py '{output}'
switches:
  switch1:
    decision: sub.decision1
    cases: {a: input1, b: sub.output1#u1}
universes:
  u1:
    decisions: {decision1: a, sub.decision1: b}
findings:
  insight1:
    claim: x
    evidence: [{artifact: output1}, {artifact: switch1}]
"""
    top = repository(tmp_path, {"astra.yaml": text, "sub/astra.yaml": SUB})
    found = [
        (r.field, r.written, r.key, r.option, r.element and r.element.kind)
        for r in stack(top).resolutions
        if r.file == Identity("")
    ]
    assert found == [
        ("inputs", "input1", None, None, "input"),
        ("inputs", "sub.output1#u1", None, None, "output"),
        ("decisions", "decision1", None, None, "decision"),
        ("decision", "sub.decision1", None, None, "decision"),
        ("case", "input1", None, "a", "input"),
        ("case", "sub.output1#u1", None, "b", "output"),
        ("selection", "decision1", "decision1", "a", "decision"),
        ("selection", "sub.decision1", "sub.decision1", "b", "decision"),
        ("artifact", "output1", None, None, "output"),
        ("artifact", "switch1", None, None, None),
    ]


SWITCHES = """\
spec_version: "0.1.0"
analyses:
  sub: {path: sub}
inputs:
  input1: {path: data/input1.csv}
  shared: {path: data/shared.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [switch1, shared]
    recipe:
      command: python make.py '{output}'
switches:
  switch1:
    decision: decision1
    cases: {a: sub.output1#u1, b: switch2}
  switch2:
    decision: sub.decision1
    cases: {a: input1, b: shared}
  shared:
    decision: decision1
    cases: {a: input1}
"""
"""Two switches, one nested in the other, read by an output; and a switch whose id an input has
too."""


def test_a_switch_is_bound_as_a_switch(tmp_path: Path) -> None:
    """Elements *switch*: an entry of `switches` is an element of its own kind, which `inputs`
    and a case take as they take an output. `Stack.switches` holds its `decision` and its cases
    by option, as resolved. An id that is an input and a switch names nothing, as one an input
    and an output share."""
    found = stack(repository(tmp_path, {"astra.yaml": SWITCHES, "sub/astra.yaml": SUB}))
    root = Identity("")
    switch1, switch2 = Element(root, "switch", "switch1"), Element(root, "switch", "switch2")
    assert list(found.switches) == [switch1, switch2, Element(root, "switch", "shared")]
    one, two = found.switches[switch1], found.switches[switch2]
    assert (one.decision.field, one.decision.element) == (
        "decision",
        Element(root, "decision", "decision1"),
    )
    assert two.decision.element == Element(Identity("sub"), "decision", "decision1")
    assert {option: case.field for option, case in one.cases.items()} == {"a": "case", "b": "case"}
    assert (one.cases["a"].pin, one.cases["a"].option, one.cases["a"].pointer) == (
        "u1",
        "a",
        ("switches", "switch1", "cases", "a"),
    )
    assert one.cases["a"].element == Element(Identity("sub"), "output", "output1")
    assert one.cases["b"].element == switch2
    assert one.decision.owner == switch1 and one.cases["b"].owner == switch1
    assert resolution(found, "switch1").element == switch1
    assert [case.element for case in two.cases.values()] == [
        Element(root, "input", "input1"),
        None,
    ]
    assert [r.element for r in found.resolutions if r.written == "shared"] == [None, None]
