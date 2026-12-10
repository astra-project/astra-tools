"""The commands `validate`, `schema`, `guide` and `spec`, on what they
promise: output, `--json` shape and exit codes. The others are in `test_commands.py`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra._internal.analysis import validate
from astra._internal.documents.catalogue import Catalogue
from astra.cli import COMMANDS, main
from tests.conftest import MINIMAL, analysis, git_init, repository


def astra(*args: str, env: dict[str, str] | None = None) -> Result:
    return CliRunner().invoke(main, list(args), env=env)


def test_help_names_every_command() -> None:
    result = astra("--help")
    assert result.exit_code == 0
    for name in COMMANDS:
        assert f"  {name} " in result.stdout
    assert set(COMMANDS) == {
        "gha",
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


def test_validate_with_no_file_validates_the_top_of_each_repository_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each astra.yaml under the current folder, hidden, vendored and results folders skipped,
    gives the analysis at the top of its repository, validated once: one a declaration reaches
    is validated with it, and a note names one that none reaches, which isn't validated."""
    top = analysis(git_init(tmp_path / "top"), MINIMAL + "analyses:\n  one: {path: one}\n")
    analysis(top / "one", MINIMAL + "analyses:\n  part: {path: part}\n")
    analysis(top / "one" / "part")
    analysis(top / "two", MINIMAL + "name: x\n")
    for skipped in (".hidden", "node_modules", "results"):
        analysis(top / skipped, MINIMAL + "name: x\n")
    other = analysis(git_init(top / "other"), MINIMAL + "name: x\n")
    unreached = (
        "Note: no declaration reaches `two/astra.yaml`, so it isn't validated; "
        "validating the analysis at the top of the repository."
    )
    monkeypatch.chdir(top)
    result = astra("validate")
    assert result.exit_code == 1
    lines = result.stdout.splitlines()
    assert lines[:2] == ["astra.yaml: valid, 0 error(s), 0 warning(s)", unreached]
    assert "astra.yaml: invalid, 1 error(s), 0 warning(s)" in lines
    assert lines[-1] == "1/2 file(s) failed validation: other/astra.yaml"
    monkeypatch.chdir(top / "one")
    result = astra("validate", "--json")
    assert result.exit_code == 0
    # With no FILE, a list: the report of each repository's top.
    assert json.loads(result.stdout) == [api.validate(top).to_json()]
    assert result.stderr == (
        "Note: `one` is a sub-analysis; validating the analysis at the top of the repository, "
        "`..`.\n"
    )
    monkeypatch.chdir(top)
    result = astra("validate", "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout) == [
        api.validate(top).to_json(),
        api.validate(other).to_json(),
    ]
    assert result.stderr == unreached + "\n"


def test_validate_of_a_folder_below_the_top_validates_the_top_with_a_note(
    tmp_path: Path,
) -> None:
    """The note says what the folder is to the analysis at the top: the folder of one of its
    sub-analyses, one whose astra.yaml no declaration reaches, or one with none; beside JSON,
    on stderr."""
    top = analysis(git_init(tmp_path), MINIMAL + "analyses:\n  stage: {path: stage}\n")
    analysis(top / "stage")
    analysis(top / "apart", MINIMAL + "name: x\n")
    (top / "src").mkdir()
    said = (
        "; validating the analysis at the top of the repository, "
        f"`{os.path.relpath(top.resolve())}`."
    )
    for folder, what in (
        ("stage", "Note: `stage` is a sub-analysis"),
        ("apart", "Note: no declaration reaches `apart/astra.yaml`, so it isn't validated"),
        ("src", "Note: `src` holds no astra.yaml"),
    ):
        result = astra("validate", str(top / folder))
        assert result.exit_code == 0
        assert result.stdout.splitlines()[:2] == [
            what + said,
            "astra.yaml: valid, 0 error(s), 0 warning(s)",
        ]
        result = astra("validate", str(top / folder), "--json")
        assert json.loads(result.stdout) == api.validate(top).to_json()
        assert result.stderr == what + said + "\n"
    assert "Note:" not in astra("validate", str(top)).output


def test_validate_with_no_file_below_the_top_validates_the_top_with_a_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a folder below the top, as with FILE: the note on the current folder first, then the
    top's report, the top named by its path from here."""
    top = analysis(git_init(tmp_path), MINIMAL + "analyses:\n  stage: {path: stage}\n")
    analysis(top / "stage")
    (top / "src").mkdir()
    for folder, what in (
        ("stage", "Note: `stage` is a sub-analysis"),
        ("src", "Note: `src` holds no astra.yaml"),
    ):
        monkeypatch.chdir(top / folder)
        result = astra("validate")
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines()[:2] == [
            what + "; validating the analysis at the top of the repository, `..`.",
            "astra.yaml: valid, 0 error(s), 0 warning(s)",
        ]


@pytest.mark.parametrize("top_file", [MINIMAL + "analyses: {stage: {path: stage}\n", None])
def test_where_the_top_cant_be_read_no_note_says_what_declares_a_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, top_file: str | None
) -> None:
    """A top that isn't YAML, or holds no astra.yaml, declares nothing anyone can read, so no
    note says that no declaration reaches `stage`: from the top, there is none; given `stage`,
    the note says only which analysis is validated."""
    top = git_init(tmp_path)
    if top_file is not None:
        analysis(top, top_file)
    analysis(top / "stage")
    monkeypatch.chdir(top)
    result = astra("validate")
    assert result.exit_code == 1, result.output
    assert "Note:" not in result.output
    monkeypatch.chdir(top / "stage")
    result = astra("validate", ".")
    assert result.exit_code == 1, result.output
    assert result.stdout.splitlines()[0] == (
        "Note: validating the analysis at the top of the repository, `..`."
    )


def test_validate_with_no_file_and_no_analysis_here_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(git_init(tmp_path))
    result = astra("validate")
    assert (result.exit_code, result.stdout) == (1, "Error: No astra.yaml found here.\n")


NO_ANALYSIS = [("validate",), ("validate", "."), ("validate", "--json"), ("info",)]
NO_ANALYSIS += [("view", "u1"), ("status",), ("history", "timeline", "result")]
"""Each command that reads an analysis, asked for the current folder's."""


@pytest.mark.parametrize("command", NO_ANALYSIS, ids=" ".join)
def test_where_there_is_no_analysis_every_command_exits_alike(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: tuple[str, ...]
) -> None:
    """A folder in no repository that holds no astra.yaml is nothing to judge: exit 2, with
    why on standard error, whichever command is asked. A repository whose top holds none is an
    analysis that breaks a `MUST` (`MISSING_TOP_ANALYSIS`): exit 1."""
    monkeypatch.chdir(tmp_path)
    result = astra(*command)
    assert (result.exit_code, result.stdout) == (2, "")
    assert result.stderr == (
        f"astra: {'.' if command == ('validate', '.') else tmp_path} has no astra.yaml file: "
        "give the folder of an analysis\n"
    )
    monkeypatch.chdir(git_init(tmp_path / "repository"))
    assert astra(*command).exit_code == 1


def test_validate_reads_the_current_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(analysis(git_init(tmp_path)))
    result = astra("validate")
    assert result.exit_code == 0
    assert result.stdout.splitlines()[-1] == "All 1 file(s) passed validation."


def test_validate_exits_2_where_there_is_no_analysis(tmp_path: Path, outside: Path) -> None:
    """A folder in no repository with no astra.yaml, or no folder; a repository whose top holds
    none breaks MISSING_TOP_ANALYSIS instead."""
    result = astra("validate", str(outside))
    assert result.exit_code == 2
    assert result.stderr.startswith("astra: ")
    assert "has no astra.yaml" in result.stderr
    assert astra("validate", str(tmp_path / "missing")).exit_code == 2
    (tmp_path / "file").write_text("x")
    assert astra("validate", str(tmp_path / "file")).exit_code == 2
    result = astra("validate", str(git_init(tmp_path / "repo")))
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


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(("schema", "show", "analysis"), id="printed by click"),
        pytest.param(("validate", "{top}"), id="printed through rich"),
        pytest.param(("status", "--all", "{top}"), id="printed through rich, a failed check"),
        pytest.param(
            ("history", "timeline", "result", "{top}/below"),
            id="printed where a file that can't be read is reported",
        ),
    ],
)
def test_a_closed_output_ends_the_command_quietly(tmp_path: Path, command: tuple[str, ...]) -> None:
    """Where what reads the output stops reading it, as `head` does, the command ends with 141,
    the code of one stopped by SIGPIPE, and nothing on standard error: whatever prints, rich
    too, whose own way is exit 1, and the note on a folder below the top, which `history`
    prints where an OSError is a file that can't be read."""
    top = repository(tmp_path, {"astra.yaml": MINIMAL, "below/file": ""})
    read, write = os.pipe()
    os.close(read)  # a reader that has already stopped
    try:
        ended = subprocess.run(
            [
                sys.executable,
                "-c",
                "from astra.cli import main; main()",
                *(part.format(top=top) for part in command),
            ],
            stdout=write,
            stderr=subprocess.PIPE,
            check=False,
        )
    finally:
        os.close(write)
    assert (ended.returncode, ended.stderr) == (141, b"")
