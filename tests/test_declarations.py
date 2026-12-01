"""Declarations: `DECLARATION_OUTSIDE_REPOSITORY`, for a path above the top or into another
repository, and `MISSING_DECLARED_ANALYSIS`, for a folder with no `astra.yaml` or, with a
`commit`, below the top, with what an invalid declared file leaves unchecked."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from tests.conftest import MINIMAL, git, head, repository


def declaring(analyses: str, outputs: str = "result") -> str:
    """An analysis that declares `analyses` (a flow map), with one output `outputs`."""
    return MINIMAL.replace("  result:", f"  {outputs}:") + f"analyses: {analyses}\n"


def found(report: api.ValidationReport) -> list[tuple[str, str, str, str | None]]:
    return [
        (d.code, d.location.file, d.location.pointer, d.location.key) for d in report.diagnostics
    ]


# --- DECLARATION_OUTSIDE_REPOSITORY ---


@pytest.mark.parametrize("path", ["..", "../..", "sub/../..", "./../repo"])
def test_a_path_above_the_top_breaks_declaration_outside_repository(
    tmp_path: Path, path: str
) -> None:
    """Read as text, the path goes above the top of the repository's working tree, whatever is
    on disk there; MISSING_DECLARED_ANALYSIS isn't checked."""
    top = repository(tmp_path / "repo", {"astra.yaml": declaring(f"{{up: {{path: '{path}'}}}}")})
    report = api.validate(top)
    assert found(report) == [
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/analyses/up/path", None)
    ]
    location = report.diagnostics[0].location
    assert (location.line, location.column) == (8, 23)


def test_a_path_inside_the_working_tree_keeps_it(tmp_path: Path) -> None:
    """`stage`'s `..` reaches the analysis, and `../other` its sibling, both inside the
    repository's working tree; `x/../stage` is `stage`."""
    stage = declaring("{parent: {path: ..}, other: {path: ../other}}", "stage_result")
    files = {
        "astra.yaml": declaring("{stage: {path: stage}, round: {path: x/../stage}}"),
        "stage/astra.yaml": stage,
        "other/astra.yaml": MINIMAL,
    }
    assert found(api.validate(repository(tmp_path, files))) == []


def test_a_path_is_read_from_its_own_file_up_to_the_top_of_the_repository(
    tmp_path: Path,
) -> None:
    """From a sub-analysis, `..` stays inside, and a path above the top breaks the rule in its
    own file. The analysis is the one at the top, whichever folder of the repository is
    validated."""
    files = {
        "astra.yaml": declaring("{stage: {path: stage}}"),
        "stage/astra.yaml": declaring("{parent: {path: ..}, inner: {path: inner}}"),
        "stage/inner/astra.yaml": declaring("{grand: {path: ../../..}}"),
    }
    top = repository(tmp_path, files)
    expected = [
        ("DECLARATION_OUTSIDE_REPOSITORY", "stage/inner/astra.yaml", "/analyses/grand/path", None)
    ]
    assert found(api.validate(top)) == expected
    assert found(api.validate(top / "stage" / "inner")) == expected


@pytest.fixture(scope="module")
def another(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    """An analysis declaring a submodule's folder, a folder inside it, and a folder that is the
    top of another repository in its working tree, which it doesn't track."""
    library = repository(tmp_path_factory.mktemp("library"), {"astra.yaml": MINIMAL})
    library = repository(library, {"inner/astra.yaml": MINIMAL})
    analyses = (
        "{library: {path: library}, deep: {path: library/inner}, nested: {path: nested},"
        " inside: {path: ./nested/../library}}"
    )
    top = repository(tmp_path_factory.mktemp("repo"), {"astra.yaml": declaring(analyses)})
    git(top, "submodule", "--quiet", "add", str(library), "library")
    repository(top, {})
    repository(top / "nested", {"astra.yaml": MINIMAL})
    return api.validate(top)


def test_a_path_into_another_repository_breaks_declaration_outside_repository(
    another: api.ValidationReport,
) -> None:
    """A submodule, a folder inside it, and a repository of its own in the working tree are in
    another repository than the declaring file: an analysis there is declared by `url` and a
    `commit`. MISSING_DECLARED_ANALYSIS isn't checked."""
    assert found(another) == [
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", f"/analyses/{id_}/path", None)
        for id_ in ("library", "deep", "nested", "inside")
    ]
    message = next(d.message for d in another.diagnostics if "/deep/" in d.location.pointer)
    assert "`library/inner`, in another repository" in message
    assert "`url` and a `commit`" in message


# --- MISSING_DECLARED_ANALYSIS ---


@pytest.fixture(scope="module")
def missing(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    """An analysis declaring a folder that isn't there, one with no astra.yaml, one whose
    astra.yaml is a symlink, a symlinked folder, and a folder holding an astra.yaml."""
    analyses = (
        "{gone: {path: gone}, empty: {path: empty}, aliased: {path: aliased},"
        " linked: {path: linked}, sub: {path: sub}}"
    )
    files = {
        "astra.yaml": declaring(analyses),
        "empty/notes.txt": "no analysis here\n",
        "sub/astra.yaml": declaring("{nested: {path: nested}}", "sub_result"),
    }
    top = repository(tmp_path_factory.mktemp("repo"), files)
    (top / "aliased").mkdir()
    (top / "aliased" / "astra.yaml").symlink_to("../sub/astra.yaml")
    (top / "linked").symlink_to("sub")
    return api.validate(top)


def test_a_folder_without_an_astra_yaml_file_breaks_missing_declared_analysis(
    missing: api.ValidationReport,
) -> None:
    """No folder, no astra.yaml in it, an astra.yaml that is a symlink, or a folder reached
    through one; in the analysis's file, and in `sub`'s for its `nested`."""
    assert found(missing) == [
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/gone/path", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/empty/path", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/aliased/path", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/linked/path", None),
        ("MISSING_DECLARED_ANALYSIS", "sub/astra.yaml", "/analyses/nested/path", None),
    ]
    assert all(d.level == "error" for d in missing.diagnostics)


def test_a_folder_holding_an_astra_yaml_keeps_it(missing: api.ValidationReport) -> None:
    """`sub` is a sub-analysis, read in the same working tree."""
    assert not any("/sub/" in d.location.pointer for d in missing.diagnostics)


def test_a_folder_below_the_top_declared_at_a_commit_breaks_missing_declared_analysis(
    tmp_path: Path,
) -> None:
    """With a `commit`, a declaration names the analysis at the top of a repository, and reaches
    its sub-analyses through it: `stage` at C1 holds an astra.yaml, but isn't the top. The top
    itself at C1, `.` from the analysis's file or `..` from a sub-analysis's, keeps it."""
    top = repository(
        tmp_path,
        {"astra.yaml": declaring("{stage: {path: stage}}"), "stage/astra.yaml": MINIMAL},
    )
    commit = head(top)
    root = declaring(
        f"{{stage: {{path: stage}}, early: {{path: stage, commit: '{commit}'}},"
        f" previous: {{path: ., commit: '{commit}'}}}}"
    )
    stage = declaring(f"{{before: {{path: .., commit: '{commit}'}}}}", "stage_result")
    report = api.validate(repository(top, {"astra.yaml": root, "stage/astra.yaml": stage}))
    assert found(report) == [
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/early/path", None)
    ]
    message = report.diagnostics[0].message
    assert "names the analysis at the top of a repository, and `stage` is below it" in message
    assert "declare the top, `.` from this file's folder" in message


def test_an_invalid_declared_file_is_there_and_its_declarations_arent_followed(
    tmp_path: Path,
) -> None:
    """`sub`'s file breaks a schema rule, which is reported; it isn't missing, and its own
    declaration of a folder that isn't there isn't checked."""
    files = {
        "astra.yaml": declaring("{sub: {path: sub}}"),
        "sub/astra.yaml": declaring("{gone: {path: gone}}", "sub_result") + "name: x\n",
    }
    report = api.validate(repository(tmp_path, files))
    assert found(report) == [("UNKNOWN_FIELD", "sub/astra.yaml", "", "name")]


def test_ids_of_other_kinds_may_be_the_same(tmp_path: Path) -> None:
    """A result is kept beside its recipe, so an output, a decision and a declaration may share
    an id."""
    text = declaring("{sub: {path: sub}}", "sub") + "decisions:\n  sub:\n    options: {a: {}}\n"
    files = {"astra.yaml": text, "sub/astra.yaml": declaring("{parent: {path: ..}}", "parent")}
    assert found(api.validate(repository(tmp_path, files))) == []
