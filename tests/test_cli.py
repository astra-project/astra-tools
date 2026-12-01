"""The commands `validate`, `schema`, `guide` and `spec`, on what they
promise: output, `--json` shape and exit codes. The others are in `test_commands.py`."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra._internal.analysis import validate
from astra._internal.documents.catalogue import Catalogue
from astra.cli import COMMANDS, main
from tests.conftest import MINIMAL, analysis, git_init


def astra(*args: str, env: dict[str, str] | None = None) -> Result:
    return CliRunner().invoke(main, list(args), env=env)


def test_help_names_every_command() -> None:
    result = astra("--help")
    assert result.exit_code == 0
    for name in COMMANDS:
        assert f"  {name} " in result.stdout
    assert set(COMMANDS) == {
        "guide",
        "history",
        "info",
        "init",
        "paper",
        "schema",
        "spec",
        "status",
        "validate",
        "view",
    }


# --- validate ---


def test_validate_exits_0_for_a_valid_analysis(tmp_path: Path) -> None:
    result = astra("validate", str(analysis(git_init(tmp_path))))
    assert result.exit_code == 0
    assert "astra.yaml: valid, 0 error(s), 0 warning(s)" in result.stdout
    assert validate.unchecked(Catalogue.load()) == ()  # every validator rule is checked
    assert "aren't checked" not in result.stdout


def test_validate_prints_line_col_level_code_message_by_file(tmp_path: Path) -> None:
    folder = analysis(git_init(tmp_path), MINIMAL.replace("type: metric", "type: plot"))
    result = astra("validate", str(folder))
    assert result.exit_code == 1
    lines = result.stdout.splitlines()
    assert lines[0] == "astra.yaml"
    assert lines[1].startswith('  4:11 error INVALID_VALUE `type` is "plot"')
    assert "astra.yaml: invalid, 1 error(s), 0 warning(s)" in result.stdout


def test_validate_respects_no_color(tmp_path: Path) -> None:
    folder = analysis(git_init(tmp_path), MINIMAL + "name: x\n")
    coloured = astra("validate", str(folder), env={"FORCE_COLOR": "1"})
    plain = astra("validate", str(folder), env={"FORCE_COLOR": "1", "NO_COLOR": "1"})
    assert "\x1b[1;31m" in coloured.stdout
    assert "31m" not in plain.stdout


def test_validate_json_of_a_file_is_its_validation_report(tmp_path: Path, outside: Path) -> None:
    """The report as `api.validate` gives it, with no ANSI escape, colour forced or not; the
    exit code still carries pass or fail."""
    folder = analysis(outside)
    result = astra("validate", str(folder), "--json", env={"FORCE_COLOR": "1"})
    assert result.exit_code == 1
    assert "\x1b" not in result.stdout
    report = json.loads(result.stdout)
    assert report == api.validate(folder).to_json()
    assert report["valid"] is False
    assert [d["code"] for d in report["diagnostics"]] == ["NOT_IN_REPOSITORY"]
    result = astra("validate", str(analysis(git_init(tmp_path / "repo")) / "astra.yaml"), "--json")
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "root": "astra.yaml",
        "valid": True,
        "diagnostics": [],
        "unchecked": [],
        "schema_version": "astra-tools.validation-report.v1",
    }


def test_validate_takes_an_astra_yaml_or_its_folder(tmp_path: Path) -> None:
    folder = analysis(git_init(tmp_path))
    assert astra("validate", str(folder / "astra.yaml")).exit_code == 0
    (folder / "universe.yaml").write_text("decisions: {}\n")
    result = astra("validate", str(folder / "universe.yaml"))
    assert result.exit_code == 2 and "universes are in astra.yaml" in result.stderr


def test_validate_with_no_file_validates_every_analysis_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The analysis of each repository that holds an astra.yaml under the current folder, at
    its top, once however many it holds, and each astra.yaml in no repository; hidden, vendored
    and results folders skipped. A sub-analysis is validated with the analysis that declares
    it, and a folder below a repository's top validates that repository's analysis."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    one = analysis(git_init(tmp_path / "one"), MINIMAL + "analyses:\n  part: {path: part}\n")
    analysis(one / "part")
    analysis(one / "loose", MINIMAL + "name: x\n")  # no sub-analysis: no one reads it
    analysis(git_init(tmp_path / "two"), MINIMAL + "name: x\n")
    analysis(tmp_path / "three")  # in no repository
    for skipped in (".hidden", "node_modules", "results"):
        analysis(tmp_path / skipped, MINIMAL + "name: x\n")
    monkeypatch.chdir(tmp_path)
    result = astra("validate")
    assert result.exit_code == 1
    assert result.stdout.count("astra.yaml: valid") == 1
    assert result.stdout.count("astra.yaml: invalid") == 2
    assert "UNKNOWN_FIELD" in result.stdout and "NOT_IN_REPOSITORY" in result.stdout
    assert result.stdout.splitlines()[-1] == (
        "2/3 file(s) failed validation: three/astra.yaml, two/astra.yaml"
    )
    monkeypatch.chdir(one / "part")
    result = astra("validate", "--json")
    assert result.exit_code == 0
    # With no FILE, a list: the report of each analysis.
    assert json.loads(result.stdout) == [api.validate(one).to_json()]
    monkeypatch.chdir(tmp_path)
    result = astra("validate", "--json")
    assert result.exit_code == 1
    assert [(r["root"], r["valid"]) for r in json.loads(result.stdout)] == [
        ("astra.yaml", True),
        ("astra.yaml", False),
        ("astra.yaml", False),
    ]


def test_validate_with_no_file_and_no_analysis_here_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(git_init(tmp_path))
    result = astra("validate")
    assert (result.exit_code, result.stdout) == (1, "Error: No astra.yaml found here.\n")


def test_validate_reads_the_current_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(analysis(git_init(tmp_path)))
    result = astra("validate")
    assert result.exit_code == 0
    assert result.stdout.splitlines()[-1] == "All 1 file(s) passed validation."


def test_validate_exits_2_where_there_is_no_analysis(tmp_path: Path, outside: Path) -> None:
    """A folder in no repository that holds no astra.yaml, a folder that isn't there and a file
    other than an astra.yaml name no analysis."""
    result = astra("validate", str(outside))
    assert result.exit_code == 2
    assert result.stderr.startswith("astra: ")
    assert "has no astra.yaml" in result.stderr
    assert astra("validate", str(tmp_path / "missing")).exit_code == 2
    (tmp_path / "file").write_text("x")
    assert astra("validate", str(tmp_path / "file")).exit_code == 2


def test_validate_of_a_repository_with_no_astra_yaml_at_its_top_exits_1(tmp_path: Path) -> None:
    """In a repository, the analysis is the astra.yaml at its top: where there is none, that is
    `MISSING_TOP_ANALYSIS`, from the top or from a folder below it."""
    top = git_init(tmp_path / "repo")
    analysis(top / "stage")
    for folder in (top, top / "stage"):
        result = astra("validate", str(folder))
        assert result.exit_code == 1
        assert "MISSING_TOP_ANALYSIS" in result.stdout


def test_an_internal_error_exits_2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(validate, "validated", broken)
    result = astra("validate", str(analysis(git_init(tmp_path))))
    assert result.exit_code == 2
    assert "internal error: RuntimeError: broken" in result.stderr


# --- guide, spec, schema ---


def test_guide_prints_astra_specs_llms_txt() -> None:
    result = astra("guide")
    assert result.exit_code == 0
    assert result.stdout_bytes == (files("astra") / "docs" / "llms.txt").read_bytes()


def test_spec_prints_the_concept_summary() -> None:
    result = astra("spec")
    assert result.exit_code == 0
    assert "ASTRA specification -- concept vocabulary" in result.stdout
    assert "astra spec <term> for detail" in result.stdout


def test_spec_describes_a_term_whatever_its_case() -> None:
    result = astra("spec", "evidence")
    assert result.exit_code == 0
    assert result.stdout.startswith("# Evidence\n")
    assert "doi" in result.stdout and "artifact" in result.stdout


def test_spec_of_an_unknown_term_lists_the_valid_ones_and_exits_1() -> None:
    result = astra("spec", "[nothing]")
    assert result.exit_code == 1
    assert result.stdout.startswith("Unknown term: [nothing]\nValid terms: Analysis, ")


def test_spec_full_dumps_every_entry() -> None:
    result = astra("spec", "--full")
    assert result.exit_code == 0
    for heading in ("# Analysis", "# Universe", "# Insight"):
        assert heading in result.stdout
    assert astra("spec", "--full", "output").exit_code == 2


@pytest.mark.parametrize(
    ("name", "file"), [("analysis", "analysis.yaml"), ("insights", "insight.yaml")]
)
def test_schema_show_prints_astra_specs_linkml_schema(name: str, file: str) -> None:
    result = astra("schema", "show", name)
    assert result.exit_code == 0
    assert result.stdout_bytes == (files("astra.schema") / file).read_bytes()


def test_schema_show_has_no_universe_schema() -> None:
    """Universes are part of the analysis schema since ASTRA 0.1."""
    assert astra("schema", "show", "universe").exit_code == 2


def test_schema_export_writes_each_linkml_schema(tmp_path: Path) -> None:
    result = astra("schema", "export", "-o", str(tmp_path / "schemas"))
    assert result.exit_code == 0
    written = {path.name for path in (tmp_path / "schemas").iterdir()}
    assert {"analysis.yaml", "insight.yaml"} <= written
