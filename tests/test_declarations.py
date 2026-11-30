"""Declared analyses: `DECLARATION_OUTSIDE_REPOSITORY`, for a declaration's `path` and for a
folder an address goes through, and `MISSING_DECLARED_ANALYSIS` for declarations by path, with
what an invalid declared file and a declaration that can't be read leave unchecked."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from tests.conftest import MINIMAL, git, repository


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
    """Tidied as text, the path goes above the top of the repository's working tree, whatever
    is on disk there; MISSING_DECLARED_ANALYSIS isn't checked."""
    top = repository(tmp_path / "repo", {"astra.yaml": declaring(f"{{up: {{path: '{path}'}}}}")})
    report = api.validate(top)
    assert found(report) == [
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/analyses/up/path", None)
    ]
    location = report.diagnostics[0].location
    assert (location.line, location.column) == (8, 23)


def test_a_path_inside_the_working_tree_keeps_it(tmp_path: Path) -> None:
    """`stage`'s `..` reaches the root, and `../other` its sibling, both inside the
    repository's working tree; `x/../stage` is `stage`."""
    stage = declaring("{parent: {path: ..}, other: {path: ../other}}", "stage_result")
    files = {
        "astra.yaml": declaring("{stage: {path: stage}, round: {path: x/../stage}}"),
        "stage/astra.yaml": stage,
        "other/astra.yaml": MINIMAL,
    }
    assert found(api.validate(repository(tmp_path, files))) == []


def test_the_top_is_the_repositorys_not_the_folder_of_the_analysis_asked_for(
    tmp_path: Path,
) -> None:
    """From an analysis below the top, `..` stays inside; and from an analysis it declares, a
    path above the top breaks the rule in its own file."""
    files = {
        "stage/astra.yaml": declaring("{parent: {path: ..}, inner: {path: inner}}"),
        "astra.yaml": MINIMAL,
        "stage/inner/astra.yaml": declaring("{grand: {path: ../../..}}"),
    }
    report = api.validate(repository(tmp_path, files) / "stage")
    assert found(report) == [
        ("DECLARATION_OUTSIDE_REPOSITORY", "stage/inner/astra.yaml", "/analyses/grand/path", None)
    ]


# --- MISSING_DECLARED_ANALYSIS ---


@pytest.fixture(scope="module")
def missing(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    """A root declaring a folder that isn't there, one with no astra.yaml, one whose astra.yaml
    is a symlink, a symlinked folder, and a folder and a submodule each holding an analysis."""
    library = repository(tmp_path_factory.mktemp("library"), {"astra.yaml": MINIMAL})
    analyses = (
        "{gone: {path: gone}, empty: {path: empty}, aliased: {path: aliased},"
        " linked: {path: linked}, sub: {path: sub}, library: {path: library}}"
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
    git(top, "submodule", "--quiet", "add", str(library), "library")
    return api.validate(repository(top, {}))


def test_a_folder_without_an_astra_yaml_file_breaks_missing_declared_analysis(
    missing: api.ValidationReport,
) -> None:
    """No folder, no astra.yaml in it, an astra.yaml that is a symlink, or a folder reached
    through one; in the root's file, and in `sub`'s for its `nested`."""
    assert found(missing) == [
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/gone/path", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/empty/path", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/aliased/path", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/linked/path", None),
        ("MISSING_DECLARED_ANALYSIS", "sub/astra.yaml", "/analyses/nested/path", None),
    ]
    assert all(d.level == "error" for d in missing.diagnostics)


def test_a_folder_or_a_submodule_holding_an_astra_yaml_keeps_it(
    missing: api.ValidationReport,
) -> None:
    """A declared analysis can be a git submodule, read at the commit its gitlink records."""
    assert not any("/sub/" in d.location.pointer for d in missing.diagnostics)
    assert not any("library" in d.location.pointer for d in missing.diagnostics)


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


def test_a_submodule_whose_gitlink_isnt_committed_is_outside_the_repository(
    tmp_path: Path,
) -> None:
    """Added and not yet committed, the submodule is a repository that no gitlink of HEAD
    records: by a declaration's `path`, and by a folder's name in an address, each breaks
    DECLARATION_OUTSIDE_REPOSITORY and nothing else, as nothing of it is read."""
    library = repository(tmp_path / "library", {"astra.yaml": MINIMAL})
    text = declaring("{library: {path: vendor/library}}").replace(
        "    recipe:", "    inputs: [vendor.library.result]\n    recipe:"
    )
    top = repository(tmp_path / "repo", {"astra.yaml": text})
    git(top, "submodule", "--quiet", "add", str(library), "vendor/library")
    assert found(api.validate(top)) == [
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/outputs/result/inputs/0", None),
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/analyses/library/path", None),
    ]
    assert found(api.validate(repository(top, {}))) == []


def test_a_submodule_cant_reach_above_its_own_repository(tmp_path: Path) -> None:
    """Read at its gitlink's commit, the submodule's `..` goes above the top of its own tree:
    reported in its file there, and at the declaration that leads to it."""
    library = repository(
        tmp_path / "library", {"astra.yaml": declaring("{parent: {path: ..}}", "theirs")}
    )
    top = repository(tmp_path / "repo", {"astra.yaml": declaring("{library: {path: library}}")})
    git(top, "submodule", "--quiet", "add", str(library), "library")
    report = api.validate(repository(top, {}))
    assert found(report) == [
        ("DECLARED_ANALYSIS_INVALID", "astra.yaml", "/analyses/library", None),
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/analyses/parent/path", None),
    ]
    assert [d.location.commit is None for d in report.diagnostics] == [True, False]


# --- Ids shared between kinds ---


def test_an_output_may_share_its_id_with_an_alias(tmp_path: Path) -> None:
    """A result is kept in its own analysis's folder under its output's id, so an alias of the
    same id names nothing a result's place could be: `sub.result` is the output of `sub`."""
    text = declaring("{sub: {path: sub}}", "sub").replace(
        "    recipe:", "    inputs: [sub.result]\n    recipe:"
    )
    files = {
        "astra.yaml": text,
        "sub/astra.yaml": declaring("{parent: {path: ..}}", "result"),
    }
    assert found(api.validate(repository(tmp_path, files))) == []


def test_ids_of_other_kinds_may_be_the_same(tmp_path: Path) -> None:
    """Only an input and an output never share an id; a decision may share one with an
    alias."""
    text = declaring("{sub: {path: sub}}") + "decisions:\n  sub:\n    options: {a: {}}\n"
    files = {"astra.yaml": text, "sub/astra.yaml": MINIMAL}
    assert found(api.validate(repository(tmp_path, files))) == []
