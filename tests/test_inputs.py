"""Inputs: `MISSING_INPUT_FILE`, `INPUT_NOT_TRACKED` and `MISPLACED_INPUT`, each path read
against git, and no `INPUT_NOT_TRACKED` where there is no file; and `RESERVED_PATH`, for a
declaration's path.

The breaking cases share one stack, each of whose inputs breaks one rule or two; the keeping
ones another, whose every input is one file, tracked, in the folder of its own `astra.yaml`: as
a file, staged, or through a stand-in."""

from __future__ import annotations

import pytest

from astra import api
from astra._internal.analysis.rules import inputs
from tests.conftest import MINIMAL, git, repository
from tests.test_standins import ANNEXED, DVC_FILE


def reading(paths: dict[str, str], analyses: str = "{}") -> str:
    """An analysis whose inputs are `paths`, by id, and which declares `analyses`."""
    entries = "".join(f"  {id_}: {{path: '{path}'}}\n" for id_, path in paths.items())
    return f"{MINIMAL}analyses: {analyses}\ninputs:\n{entries}"


def found(report: api.ValidationReport, code: str) -> list[tuple[str, str]]:
    return [(d.location.file, d.location.pointer) for d in report.diagnostics if d.code == code]


@pytest.fixture(scope="module")
def broken(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    """An analysis whose inputs each break a rule, and a sub-analysis `sub` with one."""
    data = repository(tmp_path_factory.mktemp("data"), {"x.csv": "1\n"})
    root = reading(
        {
            "gone": "data/gone.csv",
            "folder": "data",
            "linked": "link.csv",
            "through": "linked/a.csv",
            "module": "lib",
            "above": "../x.csv",
            "untracked": "data/new.csv",
            "ignored": "data/ignored.csv",
            "in_lib": "lib/x.csv",
            "dvc_untracked": "data/big.csv",
            "nested": "sub/data/x.csv",
            "kept_out": ".astra/records/x.json",
            "old_result": "results/old.csv",
            "theirs": "sub/results/x.csv",
        },
        "{sub: {path: sub}, old: {path: results/old}, hidden: {path: sub/.astra/hidden}}",
    )
    files = {
        "astra.yaml": root,
        ".gitignore": "data/ignored.csv\n",
        "data/a.csv": "1\n",
        "data/ignored.csv": "1\n",
        "sub/astra.yaml": reading({"own": "results/y.csv"}),
        "sub/data/x.csv": "1\n",
        "sub/results/x.csv": "1\n",
        "sub/results/y.csv": "1\n",
        "sub/.astra/hidden/astra.yaml": MINIMAL,
        ".astra/records/x.json": "{}\n",
        "results/old.csv": "1\n",
        "results/old/astra.yaml": MINIMAL,
    }
    top = repository(tmp_path_factory.mktemp("broken"), files)
    (top / "link.csv").symlink_to("data/a.csv")
    (top / "linked").symlink_to("data")
    git(top, "submodule", "--quiet", "add", str(data), "lib")
    repository(top, {})
    (top / "data" / "new.csv").write_text("1\n")
    (top / "data" / "big.csv.dvc").write_text(DVC_FILE.format("big.csv"))
    return api.validate(top)


def test_a_path_naming_no_file_breaks_missing_input_file(broken: api.ValidationReport) -> None:
    """Nothing there, a folder, a symlink (never followed, and no stand-in), a path through a
    symlinked folder, and a submodule, the top of another repository. A path above the top
    isn't checked by MISSING_INPUT_FILE."""
    assert found(broken, "MISSING_INPUT_FILE") == [
        ("astra.yaml", f"/inputs/{id_}/path")
        for id_ in ("gone", "folder", "linked", "through", "module")
    ]
    assert all(d.level == "error" for d in broken.diagnostics)


def test_a_file_not_in_the_index_breaks_input_not_tracked(broken: api.ValidationReport) -> None:
    """Untracked, ignored, inside a submodule, which is another repository, or with a DVC
    stand-in that isn't tracked either. No input that names no file is checked."""
    assert found(broken, "INPUT_NOT_TRACKED") == [
        ("astra.yaml", f"/inputs/{id_}/path")
        for id_ in ("untracked", "ignored", "in_lib", "dvc_untracked")
    ]


def test_a_file_outside_the_folder_of_its_astra_yaml_breaks_misplaced_input(
    broken: api.ValidationReport,
) -> None:
    """A file above the top; files inside `sub`, a sub-analysis's folder; and files in the
    `.astra/` and `results/` of its own `astra.yaml`'s folder, `sub`'s own input in its
    `results/` too. `above`, whose `..` has no segment before it, goes above the top."""
    assert found(broken, "MISPLACED_INPUT") == [
        *(
            ("astra.yaml", f"/inputs/{id_}/path")
            for id_ in ("above", "nested", "kept_out", "old_result", "theirs")
        ),
        ("sub/astra.yaml", "/inputs/own/path"),
    ]
    messages = {d.location.pointer: d.message for d in broken.diagnostics}
    assert "`sub`, a sub-analysis's folder" in messages["/inputs/nested/path"]
    assert "inside `results`, which belongs to runners" in messages["/inputs/old_result/path"]
    assert "goes above the top of the repository" in messages["/inputs/above/path"]


def test_a_declaration_in_a_runners_folder_breaks_reserved_path(
    broken: api.ValidationReport,
) -> None:
    """Declarations inside the analysis's own `results/` and `sub`'s `.astra/`: an input there is
    MISPLACED_INPUT's."""
    assert found(broken, "RESERVED_PATH") == [
        ("astra.yaml", "/analyses/old/path"),
        ("astra.yaml", "/analyses/hidden/path"),
    ]
    old = next(d for d in broken.diagnostics if d.location.pointer == "/analyses/old/path")
    assert (old.location.line, old.location.column) == (8, 42)


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    root = reading(
        {
            "input1": "data/input1.csv",
            "dotted": "./data/./input1.csv",
            "staged": "data/staged.csv",
            "plain": "notes/x.csv",
            "docs": "docs/results/x.csv",
            "near": "results2/x.csv",
            "annexed": "data/big.bin",
            "dvc": "data/huge.csv",
            "pulled": "data/pulled.csv",
            "loose": "loose/x.csv",
        },
        "{sub: {path: sub}}",
    )
    files = {
        "astra.yaml": root,
        ".gitignore": "data/huge.csv\ndata/pulled.csv\n",
        "data/input1.csv": "1\n",
        "notes/x.csv": "1\n",
        "docs/results/x.csv": "1\n",
        "results2/x.csv": "1\n",
        "data/huge.csv.dvc": DVC_FILE.format("huge.csv"),
        "data/pulled.csv": "1\n",
        "data/pulled.csv.dvc": DVC_FILE.format("pulled.csv"),
        "sub/astra.yaml": reading({"own": "data/x.csv"}),
        "sub/data/x.csv": "1\n",
        "loose/astra.yaml": MINIMAL,
        "loose/x.csv": "1\n",
    }
    top = repository(tmp_path_factory.mktemp("kept"), {})
    (top / "data").mkdir()
    (top / "data" / "big.bin").symlink_to(f"../.git/annex/objects/Jx/3M/{ANNEXED}/{ANNEXED}")
    repository(top, files)
    (top / "data" / "staged.csv").write_text("1\n")
    git(top, "add", "data/staged.csv")
    return api.validate(top)


def test_a_tracked_file_inside_its_analysis_keeps_every_rule(kept: api.ValidationReport) -> None:
    """A committed or staged file, read as text; outside every sub-analysis's folder (`notes`,
    `docs`, and `loose`, whose astra.yaml nothing declares, so that it is no sub-analysis), and
    outside every `results/` (`results2` isn't one); and a sub-analysis's input, in its own
    folder."""
    assert [d for d in kept.diagnostics if d.code in inputs.CODES] == []


def test_a_stand_in_keeps_missing_input_file_and_input_not_tracked(
    kept: api.ValidationReport,
) -> None:
    """A git-annex symlink into annex/objects/, committed; a DVC file beside a path that names
    nothing, or an ignored file. A Git LFS pointer is a file kept at the path, so it keeps both
    rules as any file does."""
    pointers = {f"/inputs/{id_}/path" for id_ in ("annexed", "dvc", "pulled")}
    assert not any(d.location.pointer in pointers for d in kept.diagnostics)
