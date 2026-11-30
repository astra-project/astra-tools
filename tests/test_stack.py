"""Binding: every analysis of the stack read once, by its identity; what joins the stack, every
analysis of the repository and of each tree it leads into; each declaration's outcome; and each
address resolved, id by id, through aliases and folders."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra._internal.analysis.stack import Element, Identity, Resolution, Stack, bind
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from astra.model.diagnostic import Diagnostic
from tests.conftest import MINIMAL, by_url, git, head, repository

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
"""The sub-analysis `sub`, which gives its parent, with `..`, the alias `parent`."""

SUB_WITH_V1 = SUB + "universes:\n  v1:\n    decisions: {decision1: a}\n"
"""`SUB` with a universe `v1`, as the root of a repository of its own has."""


def root(analyses: str = "{}", inputs: str | None = None) -> str:
    """A root that declares `analyses` (a flow map), and whose output reads `inputs` (a flow
    list) if given."""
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


def bound(top: Path, folder: str = "") -> tuple[Stack | None, tuple[Diagnostic, ...]]:
    return bind(WorktreeReader(top, Repository(top)), folder)


def stack(top: Path, folder: str = "") -> Stack:
    found, diagnostics = bound(top, folder)
    assert found is not None, diagnostics
    return found


def resolution(stack: Stack, written: str) -> Resolution:
    (found,) = [r for r in stack.resolutions if r.written == written]
    return found


# --- Identity: one analysis, however it is reached ---


def test_each_analysis_is_read_once_by_its_identity(tmp_path: Path) -> None:
    """`sub`, `./sub/` and `x/../sub` reach one folder of the working tree, and `sub`'s `..`
    leads back to the root."""
    analyses = "{sub: {path: sub}, again: {path: ./sub/}, round: {path: x/../sub}}"
    top = repository(tmp_path, {"astra.yaml": root(analyses), "sub/astra.yaml": SUB})
    found = stack(top)
    assert list(found.analyses) == [Identity(""), Identity("sub")]
    reached = {d.id: d.reached for d in found.analyses[Identity("")].declarations.values()}
    assert reached == {"sub": Identity("sub"), "again": Identity("sub"), "round": Identity("sub")}
    assert found.analyses[Identity("sub")].declarations["parent"].reached == Identity("")


def test_the_stack_starts_with_the_root_of_the_repository_and_the_analysis_asked_for(
    tmp_path: Path,
) -> None:
    """Rules *stack*: asked for `stage`, the stack holds the root too, first, and each file is
    named from the top of the repository. `stage`'s `../sub` is the root's `sub`, whose `..`
    is the root."""
    files = {
        "astra.yaml": root(),
        "stage/astra.yaml": root("{sub: {path: ../sub}}"),
        "sub/astra.yaml": SUB,
    }
    found = stack(repository(tmp_path, files), "stage")
    assert (found.root, found.start) == (Identity(""), Identity("stage"))
    assert [member.file for member in found.analyses.values()] == [
        "astra.yaml",
        "stage/astra.yaml",
        "sub/astra.yaml",
    ]
    assert found.analyses[Identity("sub")].declarations["parent"].reached == Identity("")


def test_the_stack_is_the_repositorys_whichever_analysis_is_asked_for(tmp_path: Path) -> None:
    """Rules *stack*: every analysis of the repository is in it, the root first and the others
    by their folders, then those of each other tree in the order reached; asked for the root,
    for `b` or for `a/deep`, only `start` differs."""
    library = by_url(tmp_path / "library", {"astra.yaml": MINIMAL, "inner/astra.yaml": MINIMAL})
    files = {
        "astra.yaml": root(),
        "b/astra.yaml": root(f"{{lib: {library}}}", "[lib.result]"),
        "a/deep/astra.yaml": root("{parent: {path: ../..}}", "[parent.output2]"),
        "a/astra.yaml": MINIMAL,
    }
    top = repository(tmp_path / "top", files)
    at = head(tmp_path / "library")
    members = [Identity(""), Identity("a"), Identity("a/deep"), Identity("b")]
    members += [Identity("", at), Identity("inner", at)]
    asked = {folder: stack(top, folder) for folder in ("", "b", "a/deep")}
    for folder, found in asked.items():
        assert (found.root, found.start) == (Identity(""), Identity(folder))
        assert list(found.analyses) == members
        assert found.resolutions == asked[""].resolutions


def test_a_repository_whose_top_holds_no_analysis_has_no_root_in_its_stack(tmp_path: Path) -> None:
    """The stack is bound all the same, for `MISSING_TOP_ANALYSIS` to be reported beside what
    its files break; its universes are undetermined."""
    found = stack(repository(tmp_path, {"stage/astra.yaml": root()}), "stage")
    assert list(found.analyses) == [Identity("stage")]
    assert found.universes(None) is None
    assert list(found.roots()) == []


def test_every_analysis_that_folder_names_address_joins_the_stack(tmp_path: Path) -> None:
    """Rules *stack*: the `astra.yaml` of each folder that names lead to from the root, through
    folders that hold an analysis and folders that only group, whether or not anything refers
    to it: `stages/draft`, which nothing names, as `stages/deep/inner`, which the root declares,
    and `stages`, on the way to both."""
    files = {
        "astra.yaml": root("{inner: {path: stages/deep/inner}}"),
        "stages/astra.yaml": MINIMAL,
        "stages/deep/inner/astra.yaml": MINIMAL,
        "stages/draft/astra.yaml": MINIMAL,
    }
    found, diagnostics = bound(repository(tmp_path, files))
    assert found is not None and diagnostics == ()
    assert list(found.analyses) == [
        Identity(""),
        Identity("stages"),
        Identity("stages/deep/inner"),
        Identity("stages/draft"),
    ]


def test_an_analysis_nothing_refers_to_is_read_and_reported(tmp_path: Path) -> None:
    """Case 153: `draft`, which nothing names, is part of its repository's analysis: its file is
    read, and what it breaks is reported, whichever analysis is asked for."""
    files = {
        "astra.yaml": root(),
        "stage/astra.yaml": MINIMAL,
        "draft/astra.yaml": MINIMAL + "unfinished: true\n",
    }
    top = repository(tmp_path, files)
    for folder in ("", "stage"):
        found, diagnostics = bound(top, folder)
        assert found is not None
        assert [(d.code, d.location.file, d.location.key) for d in diagnostics] == [
            ("UNKNOWN_FIELD", "draft/astra.yaml", "unfinished")
        ]


def test_an_analysis_no_folder_names_address_stays_outside_the_stack(tmp_path: Path) -> None:
    """Rules *stack*: a folder whose name is no id, an analysis's `results`, under any case, a
    symbolic link and a folder that holds another repository lead nowhere, so the `astra.yaml`
    below each, valid or not, is no part of the analysis; `group/results`, below a folder that
    only groups, is a folder like another."""
    broken = MINIMAL + "unfinished: true\n"
    files = {
        "astra.yaml": root(),
        "sub/astra.yaml": SUB,
        "my.notes/draft/astra.yaml": broken,
        ".hidden/astra.yaml": broken,
        "Results/kept/astra.yaml": broken,
        "sub/results/kept/astra.yaml": broken,
        "group/results/astra.yaml": MINIMAL,
    }
    top = repository(tmp_path / "top", files)
    (top / "linked").symlink_to("sub")
    repository(top / "nested", {"astra.yaml": broken})
    found, diagnostics = bound(top)
    assert found is not None and diagnostics == ()
    assert list(found.analyses) == [Identity(""), Identity("group/results"), Identity("sub")]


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


# --- Addresses: each resolved id by id, through aliases and folders ---


def test_an_address_leads_into_a_folder_by_its_name(tmp_path: Path) -> None:
    """Elements *namespaces*: in the root's file, `sub.output1` is the output `output1` of the
    analysis in the folder `sub`, which no entry of `analyses` declares; and the file joins the
    stack."""
    top = repository(tmp_path, {"astra.yaml": root("{}", "[sub.output1]"), "sub/astra.yaml": SUB})
    bound_ = stack(top)
    found = resolution(bound_, "sub.output1")
    assert found.element == Element(Identity("sub"), "output", "output1")
    assert [(hop.id, hop.declaration, hop.reached) for hop in found.hops] == [
        ("sub", None, Identity("sub"))
    ]
    assert (found.field, found.pointer, found.undetermined, found.snapshot) == (
        "inputs",
        ("outputs", "output2", "inputs", 0),
        False,
        False,
    )
    assert Identity("sub") in bound_.analyses


def test_a_folder_that_only_groups_analyses_gives_its_name_and_no_element(tmp_path: Path) -> None:
    """`stages/` holds no `astra.yaml`: it is a component of `stages.sub.output1`, can't be
    skipped, and declares nothing itself."""
    files = {
        "astra.yaml": root("{}", "[stages.sub.output1, sub.output1, stages.output1]"),
        "stages/sub/astra.yaml": SUB,
    }
    found = stack(repository(tmp_path, files))
    through = resolution(found, "stages.sub.output1")
    assert through.element == Element(Identity("stages/sub"), "output", "output1")
    assert [hop.reached for hop in through.hops] == [Identity("stages"), Identity("stages/sub")]
    assert Identity("stages") not in found.analyses
    skipped, grouping = resolution(found, "sub.output1"), resolution(found, "stages.output1")
    assert (skipped.element, skipped.hops[-1].outcome, skipped.undetermined) == (
        None,
        "missing",
        False,
    )
    assert (grouping.element, grouping.hops[-1].outcome, grouping.undetermined) == (
        None,
        "reached",
        False,
    )


def test_an_alias_and_a_folders_name_are_two_spellings_of_one_element(tmp_path: Path) -> None:
    """`again.output1` and `sub.output1` are one output; and `sub.parent.decision1`, through
    the alias `sub`'s file gives its `..`, is the root's own `decision1`."""
    text = root("{again: {path: sub}}", "[sub.output1, again.output1]").replace(
        "    inputs:", "    decisions: [decision1, sub.parent.decision1]\n    inputs:"
    )
    top = repository(tmp_path, {"astra.yaml": text, "sub/astra.yaml": SUB})
    found = stack(top)
    by_folder, by_alias = resolution(found, "sub.output1"), resolution(found, "again.output1")
    assert by_folder.element == by_alias.element
    assert by_folder.hops[0].declaration is None
    assert by_alias.hops[0].declaration == found.analyses[Identity("")].declarations["again"]
    back = resolution(found, "sub.parent.decision1")
    assert back.element == Element(Identity(""), "decision", "decision1")
    assert [hop.reached for hop in back.hops] == [Identity("sub"), Identity("")]


def test_a_folder_is_named_exactly_as_it_is_spelled(tmp_path: Path) -> None:
    """Without an alias, only `Sub` names the folder `Sub`; with `sub: {path: Sub}`, both do."""
    files = {"astra.yaml": root("{}", "[Sub.output1, sub.output1]"), "Sub/astra.yaml": SUB}
    found = stack(repository(tmp_path / "bare", files))
    assert resolution(found, "Sub.output1").element is not None
    assert resolution(found, "sub.output1").element is None
    files["astra.yaml"] = root("{sub: {path: Sub}}", "[Sub.output1, sub.output1]")
    found = stack(repository(tmp_path / "aliased", files))
    assert resolution(found, "Sub.output1").element == resolution(found, "sub.output1").element
    assert found.shadows == ()


def test_an_address_follows_no_symlink(tmp_path: Path) -> None:
    top = repository(
        tmp_path, {"astra.yaml": root("{}", "[linked.output1]"), "sub/astra.yaml": SUB}
    )
    (top / "linked").symlink_to("sub")
    found = resolution(stack(top), "linked.output1")
    assert (found.element, found.hops[-1].outcome, found.undetermined) == (None, "missing", False)


def test_an_address_stops_at_an_analysiss_results_folder(tmp_path: Path) -> None:
    """`Results` directly below an analysis is its reserved folder, under any case; below a
    folder that only groups analyses, `results` is a folder like another."""
    files = {
        "astra.yaml": root("{}", "[Results.stage.output1, group.results.output1]"),
        "Results/stage/astra.yaml": SUB,
        "group/results/astra.yaml": SUB,
    }
    found = stack(repository(tmp_path, files))
    kept_out = resolution(found, "Results.stage.output1")
    assert (kept_out.element, kept_out.hops[-1].outcome, kept_out.undetermined) == (
        None,
        "reserved",
        True,
    )
    assert Identity("Results/stage") not in found.analyses
    assert resolution(found, "group.results.output1").element is not None


def test_an_address_that_names_nothing_resolves_to_nothing(tmp_path: Path) -> None:
    top = repository(
        tmp_path,
        {
            "astra.yaml": root("{}", "[sub.output9, nothere.output1, sub.decision1]"),
            "sub/astra.yaml": SUB,
        },
    )
    found = stack(top)
    for written, outcome in (
        ("sub.output9", "reached"),
        ("nothere.output1", "missing"),
        ("sub.decision1", "reached"),
    ):
        assert (
            resolution(found, written).element,
            resolution(found, written).hops[-1].outcome,
        ) == (
            None,
            outcome,
        )
        assert not resolution(found, written).undetermined


def test_every_address_field_is_resolved(tmp_path: Path) -> None:
    """Each field `UNRESOLVED_ADDRESS` judges: Output.inputs, Output.decisions, a switch's
    `switch` and its cases, each keyed by an option and maybe pinned (Elements *switch*),
    Option.requires and Option.incompatible_with, the keys of Universe.decisions,
    Evidence.artifact, and an import's analysis and universe."""
    alone = SUB_WITH_V1.replace("analyses:\n  parent: {path: ..}\n", "")
    up = by_url(tmp_path / "up", {"astra.yaml": alone, "data/input1.csv": "1\n"})
    text = f"""\
spec_version: "0.1.0"
analyses:
  up: {up}
inputs:
  input1: {{path: data/input1.csv}}
decisions:
  decision1:
    options:
      a: {{requires: [sub.decision1.a]}}
      b: {{incompatible_with: [decision2.a]}}
  decision2:
    options: {{a: {{}}}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, sub.output1#u1]
    decisions: [decision1]
    recipe:
      command: python make.py '{{output}}'
  switch1:
    switch: sub.decision1
    cases: {{a: input1, b: up.output1#v1}}
universes:
  u1:
    decisions: {{decision1: a, sub.decision1: b}}
  up_v1: {{analysis: up, universe: v1}}
findings:
  insight1:
    claim: x
    evidence: [{{artifact: output1}}, {{artifact: switch1}}]
"""
    top = repository(tmp_path / "top", {"astra.yaml": text, "sub/astra.yaml": SUB})
    found = [
        (r.field, r.written, r.key, r.option, r.element and r.element.kind)
        for r in stack(top).resolutions
        if r.file == Identity("")
    ]
    assert found == [
        ("inputs", "input1", None, None, "input"),
        ("inputs", "sub.output1#u1", None, None, "output"),
        ("decisions", "decision1", None, None, "decision"),
        ("switch", "sub.decision1", None, None, "decision"),
        ("case", "input1", None, "a", "input"),
        ("case", "up.output1#v1", None, "b", "output"),
        ("requires", "sub.decision1.a", None, "a", "decision"),
        ("incompatible_with", "decision2.a", None, "a", "decision"),
        ("selection", "decision1", "decision1", "a", "decision"),
        ("selection", "sub.decision1", "sub.decision1", "b", "decision"),
        ("import", "up.v1", None, None, "universe"),
        ("artifact", "output1", None, None, "output"),
        ("artifact", "switch1", None, None, "switch"),
    ]


def test_only_the_root_of_another_repository_gives_an_import_its_universe(tmp_path: Path) -> None:
    """Elements *universe*: an import names a universe at the root of another repository, read
    at a commit. One through a sub-analysis's folder, whose `universes` are no universes, or
    back to this repository's own root, names nothing."""
    up = by_url(tmp_path / "up", {"astra.yaml": MINIMAL + "universes: {v1: {}}\n"})
    text = (
        root(f"{{up: {up}, self: {{path: .}}}}")
        + "universes:\n  u1: {}\n  theirs: {analysis: up, universe: v1}\n"
        + "  stage_v1: {analysis: sub, universe: v1}\n  own: {analysis: self, universe: u1}\n"
    )
    top = repository(tmp_path / "top", {"astra.yaml": text, "sub/astra.yaml": SUB_WITH_V1})
    found = stack(top)
    theirs = resolution(found, "up.v1")
    assert theirs.element is not None and theirs.element.analysis.folder == ""
    assert theirs.element.analysis.commit is not None and theirs.snapshot
    assert resolution(found, "sub.v1").element is None
    assert resolution(found, "self.u1").element is None


# --- Submodules: read at the commit their gitlink records ---


def library(tmp_path: Path) -> Path:
    """A repository of its own, with an analysis at its top and one in `inner/`."""
    return repository(tmp_path / "library", {"astra.yaml": MINIMAL, "inner/astra.yaml": SUB})


def with_submodule(tmp_path: Path, text: str) -> Path:
    """A repository whose root is `text`, with `library` added at `vendor/lib` and committed."""
    top = repository(tmp_path / "top", {"astra.yaml": text})
    git(top, "submodule", "--quiet", "add", str(library(tmp_path)), "vendor/lib")
    return repository(top, {})


def test_a_path_through_a_gitlink_is_read_at_the_commit_head_records(tmp_path: Path) -> None:
    """Elements *gitlink*: by a folder's name or a declaration's `path`, the submodule is read
    at the commit the gitlink has in HEAD, whatever its checkout has become, and is another
    tree than the one that leads to it. The gitlink's path is kept, for its names to be judged."""
    text = root("{inner: {path: vendor/lib/inner}}", "[vendor.lib.result, inner.output1]")
    top = with_submodule(tmp_path, text)
    pinned = head(top / "vendor" / "lib")
    git(top / "vendor" / "lib", "rm", "--quiet", "-r", "inner")
    repository(top / "vendor" / "lib", {"astra.yaml": "spec_version: '9.9.9'\n"})
    found, diagnostics = bound(top)
    assert found is not None and diagnostics == ()
    by_name = resolution(found, "vendor.lib.result")
    assert by_name.element == Element(Identity("", pinned), "output", "result")
    assert [(hop.reached, hop.snapshot) for hop in by_name.hops] == [
        (Identity("vendor"), False),
        (Identity("", pinned), True),
    ]
    declared = found.analyses[Identity("")].declarations["inner"]
    assert (declared.reached, declared.snapshot) == (Identity("inner", pinned), True)
    assert resolution(found, "inner.output1").snapshot
    assert list(found.mounts) == [(None, "vendor/lib")]


def test_a_submodule_is_read_whole_once_something_names_it_and_not_otherwise(
    tmp_path: Path,
) -> None:
    """Case 155: a submodule nothing names stays outside the stack, for no folder name enters
    another repository unasked; one an address leads into is another tree, read whole, so its
    `inner`, which nothing names, is in the stack too."""
    unnamed = stack(with_submodule(tmp_path / "unnamed", root()))
    assert list(unnamed.analyses) == [Identity("")]
    assert not unnamed.mounts
    top = with_submodule(tmp_path / "named", root("{}", "[vendor.lib.result]"))
    pinned = head(top / "vendor" / "lib")
    named = stack(top)
    assert list(named.analyses) == [Identity(""), Identity("", pinned), Identity("inner", pinned)]


def test_a_submodule_that_isnt_checked_out_is_read_from_its_url(tmp_path: Path) -> None:
    top = with_submodule(tmp_path, root("{}", "[vendor.lib.result]"))
    pinned = head(top / "vendor" / "lib")
    git(top, "submodule", "--quiet", "deinit", "--force", "vendor/lib")
    found = resolution(stack(top), "vendor.lib.result")
    assert found.element == Element(Identity("", pinned), "output", "result")


def test_a_repository_that_no_committed_gitlink_records_is_outside(tmp_path: Path) -> None:
    """A submodule added and not yet committed, by a declaration's `path` and by a folder's
    name: HEAD has no gitlink for it, so it is another repository, which nothing here reads."""
    text = root("{lib: {path: vendor/lib}}", "[vendor.lib.result]")
    top = repository(tmp_path / "top", {"astra.yaml": text})
    git(top, "submodule", "--quiet", "add", str(library(tmp_path)), "vendor/lib")
    found = stack(top)
    declared = found.analyses[Identity("")].declarations["lib"]
    assert (declared.outcome, declared.reached) == ("outside", None)
    by_name = resolution(found, "vendor.lib.result")
    assert (by_name.hops[-1].outcome, by_name.element, by_name.undetermined) == (
        "outside",
        None,
        True,
    )
    assert list(found.analyses) == [Identity("")]


# --- Aliases that hide a folder ---


def test_an_alias_that_hides_a_folder_leading_to_an_analysis_is_kept(tmp_path: Path) -> None:
    """`Stages` collides with the folder `stages`, which leads to an analysis through a folder
    that only groups; `plain`, with a folder that leads to none, and `sub`, an alias for the
    very folder of its name, hide nothing. The analysis the folder leads to is in the stack as
    any other of the repository is."""
    files = {
        "astra.yaml": root("{Stages: {path: sub}, plain: {path: sub}, sub: {path: sub}}"),
        "sub/astra.yaml": SUB,
        "stages/group/inner/astra.yaml": MINIMAL,
        "plain/notes.txt": "nothing here\n",
    }
    found, diagnostics = bound(repository(tmp_path, files))
    assert found is not None and diagnostics == ()
    assert [(shadow.owner, shadow.id, shadow.folder) for shadow in found.shadows] == [
        (Identity(""), "Stages", "stages")
    ]
    assert list(found.analyses) == [Identity(""), Identity("stages/group/inner"), Identity("sub")]


SWITCHES = """\
spec_version: "0.1.0"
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
  switch1:
    switch: decision1
    cases: {a: sub.output1#v1, b: switch2}
  switch2:
    switch: sub.decision1
    cases: {a: input1, b: shared}
  shared:
    switch: decision1
    cases: {a: input1}
"""
"""Two switches, one nested in the other, read by an output; and a switch whose id an input has
too."""


def test_a_switch_is_bound_as_a_switch(tmp_path: Path) -> None:
    """Elements *switch*: a switch is an entry of `outputs` but an element of its own kind, which
    `inputs`, a case and `artifact` take as they take an output, and never of kind `output`.
    `Stack.switches` holds its `switch` and its cases by option, as resolved. An id that is an
    input and a switch names nothing, as one an input and an output share."""
    found = stack(repository(tmp_path, {"astra.yaml": SWITCHES, "sub/astra.yaml": SUB}))
    root = Identity("")
    switch1, switch2 = Element(root, "switch", "switch1"), Element(root, "switch", "switch2")
    assert list(found.switches) == [switch1, switch2, Element(root, "switch", "shared")]
    one, two = found.switches[switch1], found.switches[switch2]
    assert (one.decision.field, one.decision.element) == (
        "switch",
        Element(root, "decision", "decision1"),
    )
    assert two.decision.element == Element(Identity("sub"), "decision", "decision1")
    assert {option: case.field for option, case in one.cases.items()} == {"a": "case", "b": "case"}
    assert (one.cases["a"].pin, one.cases["a"].option, one.cases["a"].pointer) == (
        "v1",
        "a",
        ("outputs", "switch1", "cases", "a"),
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
