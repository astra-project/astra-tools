"""The commands `info` and `init`, and what they read an analysis through, on what they
promise: output, exit codes and what they leave on disk."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra.cli import main
from tests.conftest import MINIMAL, analysis, build, git, git_init, repository


def astra(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


# --- info ---


ROOT = """\
spec_version: "0.1.0"
label: Example analysis
analyses:
  subanalysis: {path: subanalysis}
  missing: {path: nothere}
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
      command: python src/output1.py '{inputs.input1}' '{decisions.decision1}' '{output}'
universes:
  u1:
    decisions: {decision1: a, subanalysis.decision1: a}
  u2:
    derived_from: u1
    decisions: {decision1: b}
"""

SUBANALYSIS = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
"""


VALID = ROOT.replace("  missing: {path: nothere}\n", "")
"""`ROOT` without what makes it invalid: a declaration that reaches nothing."""


def test_info_shows_the_analysis_in_brief(tmp_path: Path) -> None:
    """The label and counts of the analysis at the top, then its inputs, outputs, decisions and
    universes, each universe with what it selects; then each analysis it declares. A switch is
    no output of the resolved analysis, so none is shown, and `output1` has its results
    whichever case it takes; so does `subanalysis`'s, which nothing reads."""
    files = {"astra.yaml": MINIMAL, "subanalysis/astra.yaml": SUBANALYSIS, "data/input1.csv": "1\n"}
    top = repository(tmp_path, files)
    switch = "switches:\n  switch1:\n    decision: decision1\n    cases: {a: output1, b: input1}\n"
    switch += "universes:\n"
    repository(top, {"astra.yaml": VALID.replace("universes:\n", switch, 1)})
    result = astra("info", "-f", str(top / "astra.yaml"))
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert lines[:2] == ["Example analysis", "Spec version: 0.1.0"]
    assert "Inputs: 1 | Outputs: 1 | Decisions: 1 | Universes: 2" in lines
    assert "Layout: 1 sub-analysis in subanalysis/" in lines
    assert "Results: 4" in lines
    shown = " ".join(result.stdout.split())
    for part in ("Inputs:", "Outputs:", "Decisions:", "Universes:"):
        assert f"\n{part}\n" in result.stdout
    assert "input1 │ data/input1.csv" in shown
    assert "output1 │ metric │ json" in shown and "switch1" not in shown
    assert "decision1:" in shown and "Analysis: subanalysis" in shown
    # The effective selection, of every decision: `u2` is derived from `u1`, and selects `b`
    # itself.
    assert "  u1: decisions.decision1 = a, subanalysis.decisions.decision1 = a" in lines
    assert "  u2: decisions.decision1 = b, subanalysis.decisions.decision1 = a" in lines


def test_info_shows_each_other_analysis_of_the_stack_after_the_top(tmp_path: Path) -> None:
    """Each analysis the one at the top declares, directly or not, by its key and its file, one
    at a commit with the commit. The layout line counts sub-analyses apart from analyses read
    at a commit."""
    files = {"astra.yaml": MINIMAL, "subanalysis/astra.yaml": SUBANALYSIS, "data/input1.csv": "1\n"}
    top = repository(tmp_path, files)
    first = git(top, "rev-parse", "HEAD").strip()
    declared = f"  previous: {{path: ., commit: '{first}'}}\ninputs:\n"
    repository(top, {"astra.yaml": VALID.replace("inputs:\n", declared, 1)})
    result = astra("info", "-f", str(top / "astra.yaml"), "-o")
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert "Layout: 1 sub-analysis in subanalysis/; 1 analysis at a commit" in lines
    assert "Analysis: subanalysis  subanalysis/astra.yaml" in lines
    assert f"Analysis: previous  astra.yaml at {first}" in lines
    assert result.stdout.count("\nOutputs:\n") == 3 and "\nDecisions:\n" not in result.stdout
    assert lines.index("Example analysis") < lines.index(
        "Analysis: subanalysis  subanalysis/astra.yaml"
    )


def test_info_of_an_analysis_that_breaks_a_must_shows_why_and_exits_1(
    tmp_path: Path, outside: Path
) -> None:
    """Only a valid analysis resolves, as text or as JSON: the errors are shown as
    `astra validate` shows them."""
    files = {"astra.yaml": VALID, "subanalysis/astra.yaml": SUBANALYSIS + "name: x\n"}
    declaring = repository(tmp_path / "declaring", {**files, "data/input1.csv": "1\n"})
    invalid = analysis(git_init(tmp_path / "repo"), MINIMAL + "name: x\n")
    for folder in (declaring, invalid, analysis(outside)):
        result = astra("info", "--file", str(folder / "astra.yaml"))
        assert result.exit_code == 1
        assert result.stdout == astra("validate", str(folder)).stdout
        assert "error" in result.stdout


def test_info_exits_1_where_the_top_of_the_repository_holds_no_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The analysis is the one at the top, which breaks MISSING_TOP_ANALYSIS."""
    monkeypatch.chdir(git_init(tmp_path))
    result = astra("info")
    assert result.exit_code == 1
    assert "MISSING_TOP_ANALYSIS" in result.stdout


def test_info_reads_the_analysis_at_the_top_from_any_folder_of_its_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a note that says so, on stderr beside JSON."""
    top = repository(tmp_path, {"astra.yaml": MINIMAL})
    (top / "src").mkdir()
    monkeypatch.chdir(top / "src")
    said = (
        "Note: `src` holds no astra.yaml; reading the analysis at the top of the repository, `..`."
    )
    result = astra("info")
    assert result.exit_code == 0
    assert result.stdout.splitlines()[0] == said
    assert "Inputs: 0 | Outputs: 1 | Decisions: 0 | Universes: 0" in result.stdout
    result = astra("info", "--json")
    assert (json.loads(result.stdout), result.stderr) == (api.resolve(top).to_json(), said + "\n")


NOTED = """\
spec_version: "0.1.0"
analyses:
  stage: {path: stage}
decisions:
  method:
    options: {a: {}}
outputs:
  result:
    type: metric
    format: json
    decisions: [method]
    recipe:
      command: python make.py '{decisions.method}' '{output}'
universes:
  u1:
    decisions: {method: a}
"""


@pytest.mark.parametrize(
    "args, err",
    [
        (["view", "u1"], False),
        (["status"], False),
        (["status", "--json"], True),
        (["history", "timeline", "result#u1"], False),
        (["history", "get", "result#u1@HEAD"], True),
    ],
)
def test_each_command_that_reads_an_analysis_notes_a_folder_below_the_top(
    tmp_path: Path, args: list[str], err: bool
) -> None:
    """As `info` and `validate` do: first, on stdout, or on stderr beside JSON or bytes, and
    the answer is the top's, as from the top."""
    top = repository(tmp_path, {"astra.yaml": NOTED, "stage/astra.yaml": MINIMAL})
    build(top)
    git(top, "add", "--all")
    git(top, "commit", "--quiet", "--message", "built")
    said = (
        "Note: `stage` is a sub-analysis; reading the analysis at the top of the repository, "
        f"`{os.path.relpath(top.resolve())}`.\n"
    )
    below, above = astra(*args, str(top / "stage")), astra(*args, str(top))
    assert below.exit_code == above.exit_code == 0, below.output
    if err:
        assert (below.stdout, below.stderr) == (above.stdout, said)
    else:
        assert (below.stdout, below.stderr) == (said + above.stdout, "")


def test_info_shows_only_the_parts_asked_for(tmp_path: Path) -> None:
    files = {"astra.yaml": MINIMAL, "subanalysis/astra.yaml": SUBANALYSIS, "data/input1.csv": "1\n"}
    top = repository(tmp_path, files)
    repository(top, {"astra.yaml": VALID})
    shown = astra("info", "-f", str(top / "astra.yaml"), "-d", "-i").stdout
    parts = [part for part in ("Inputs:", "Outputs:", "Decisions:", "Universes:")]
    assert [part for part in parts if f"\n{part}\n" in shown] == ["Inputs:", "Decisions:"]


def test_info_json_is_the_analysis_as_it_resolves(tmp_path: Path) -> None:
    """The resolved analysis, as `api.resolve` gives it, which only a valid analysis has: one
    that breaks a MUST gets the validator's report, and exit 1."""
    files = {"astra.yaml": MINIMAL, "subanalysis/astra.yaml": SUBANALYSIS, "data/input1.csv": "1\n"}
    top = repository(tmp_path, files)
    repository(top, {"astra.yaml": VALID})
    result = astra("info", "-f", str(top / "astra.yaml"), "--json")
    assert result.exit_code == 0
    document = json.loads(result.stdout)
    assert document == api.resolve(top).to_json()
    root, sub = document["analyses"]
    assert (root["key"], root["label"]) == ("", "Example analysis")
    assert root["declares"] == {"subanalysis": "subanalysis"}
    assert sub["folder"] == "subanalysis"
    repository(top, {"astra.yaml": ROOT})
    result = astra("info", "-f", str(top / "astra.yaml"), "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout) == api.validate(top).to_json()


# --- init ---


def test_init_makes_an_analysis_in_a_new_repository_that_validates(tmp_path: Path) -> None:
    folder = tmp_path / "new" / "analysis"
    result = astra("init", str(folder))
    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        "✓ created astra.yaml",
        "✓ created .gitignore",
        "✓ created .git",
        f"✓ Converged ASTRA analysis scaffold: {folder}",
    ]
    assert (folder / ".git").is_dir() and (folder / ".gitignore").is_file()
    assert api.validate(folder).diagnostics == ()
    assert astra("validate", str(folder)).exit_code == 0


def test_init_converges_and_never_overwrites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run again, it changes nothing; on a folder with an astra.yaml of its own, it keeps it.
    Where git knows who commits, the new repository gets a first commit."""
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "astra-tools tests")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tests@astra.invalid")
    folder = tmp_path / "analysis"
    assert astra("init", str(folder)).exit_code == 0
    assert git(folder, "log", "--format=%s").strip() == "Initial ASTRA analysis structure"
    again = astra("init", str(folder))
    assert (again.exit_code, again.stdout) == (0, f"✓ {folder} already converged\n")
    (folder / "astra.yaml").write_text("mine\n")
    assert astra("init", str(folder)).exit_code == 0
    assert (folder / "astra.yaml").read_text() == "mine\n"
    assert astra("init", str(folder), "--no-git").exit_code == 2  # an analysis is in a repository


def test_init_check_writes_nothing_and_json_reports(tmp_path: Path) -> None:
    folder = tmp_path / "analysis"
    result = astra("init", str(folder), "--check", "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout) == {
        "converged": False,
        "created": ["astra.yaml", ".gitignore", ".git"],
        "repaired": [],
        "unchanged": [],
        "warnings": [],
    }
    assert not folder.exists()
    assert astra("init", str(folder)).exit_code == 0
    done = astra("init", str(folder), "--check")
    assert (done.exit_code, done.stdout) == (0, f"✓ {folder} is converged — nothing to do\n")


def test_init_analysis_writes_an_empty_analysis_and_nothing_else(tmp_path: Path) -> None:
    """What `astra init` and downstream tools scaffold through: an astra.yaml, valid once its
    folder is in a repository whose top holds one, with no universes folder. Nothing is
    written at the top: the next validation reports MISSING_TOP_ANALYSIS."""
    top = git_init(tmp_path)
    api.init_analysis(top / "stage")
    assert [path.name for path in (top / "stage").iterdir()] == ["astra.yaml"]
    assert sorted(path.name for path in top.iterdir()) == [".git", "stage"]
    assert 'label: "stage"' in (top / "stage" / "astra.yaml").read_text()
    codes = [d.code for d in api.validate(top / "stage").diagnostics]
    assert codes == ["MISSING_TOP_ANALYSIS"]
    api.init_analysis(top)
    assert api.validate(top / "stage").diagnostics == ()


def test_init_analysis_is_idempotent(tmp_path: Path) -> None:
    """Called again it changes nothing, and it never writes over an analysis: not one a user
    has edited, and not a link that leads nowhere."""
    top = git_init(tmp_path)
    api.init_analysis(top)
    scaffold = (top / "astra.yaml").read_bytes()
    api.init_analysis(top)
    assert (top / "astra.yaml").read_bytes() == scaffold
    (top / "astra.yaml").write_text(MINIMAL)
    api.init_analysis(top)
    assert (top / "astra.yaml").read_text() == MINIMAL
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "astra.yaml").symlink_to("nowhere.yaml")
    api.init_analysis(linked)
    assert (linked / "astra.yaml").is_symlink() and not (linked / "nowhere.yaml").exists()


@pytest.mark.parametrize("options", [(), ("--check",), ("--check", "--json")])
def test_init_refuses_a_folder_below_a_top_that_holds_no_analysis(
    tmp_path: Path, options: tuple[str, ...]
) -> None:
    """An analysis is at the top of its repository (`MISSING_TOP_ANALYSIS`), so a scaffold
    below a top that holds no astra.yaml would be none: nothing is written, whether the folder
    is there or not, and the message names the top to start at."""
    top = git_init(tmp_path / "top")
    (top / "there").mkdir()
    for folder in (top / "there", top / "not" / "made"):
        result = astra("init", str(folder), *options)
        assert result.exit_code == 2 and result.stdout == ""
        assert f"{folder} is below the top of the git repository at" in result.stderr
        assert f"run `astra init {os.path.relpath(top)}` first" in result.stderr
    assert sorted(path.name for path in top.iterdir()) == [".git", "there"]
    assert list((top / "there").iterdir()) == []


def test_init_below_a_top_that_holds_an_analysis_starts_a_sub_analysis(tmp_path: Path) -> None:
    """The scaffold is made, in no repository of its own, and a note says how to declare it,
    in the JSON's `warnings` too, until a declaration of the analysis names the folder: one of
    the top's, or of a sub-analysis's. A folder declared before it is made gets no note."""
    top = git_init(tmp_path / "top")
    assert astra("init", str(top)).exit_code == 0
    note = (
        "no declaration names `clean`, so it is no part of the analysis yet: declare it in "
        f"{os.path.relpath(top / 'astra.yaml')}, under `analyses`, such as "
        "`clean: {path: clean}`."
    )
    checked = astra("init", str(top / "clean"), "--check", "--json")
    assert checked.exit_code == 1 and not (top / "clean").exists()
    assert json.loads(checked.stdout)["warnings"] == [note]
    result = astra("init", str(top / "clean"))
    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        "✓ created astra.yaml",
        "✓ created .gitignore",
        f"✓ Converged ASTRA analysis scaffold: {top / 'clean'}",
        f"Note: {note}",
    ]
    assert sorted(path.name for path in (top / "clean").iterdir()) == [".gitignore", "astra.yaml"]
    again = astra("init", str(top / "clean"))
    assert again.stdout.splitlines() == [f"✓ {top / 'clean'} already converged", f"Note: {note}"]
    with (top / "astra.yaml").open("a") as file:
        file.write("analyses:\n  clean: {path: clean}\n  later: {path: later}\n")
    for folder in ("clean", "later"):
        done = astra("init", str(top / folder), "--json")
        assert (done.exit_code, json.loads(done.stdout)["warnings"]) == (0, [])
    with (top / "clean" / "astra.yaml").open("a") as file:
        file.write("analyses:\n  inner: {path: inner}\n")
    assert "Note: " not in astra("init", str(top / "clean" / "inner")).stdout
    git(top, "add", "--all")
    assert api.validate(top).diagnostics == ()


@pytest.mark.parametrize(
    ("name", "declared"),
    [
        ("my-analysis", "my_analysis: {path: my-analysis}"),
        ("2024 Data", 'analysis_2024_data: {path: "2024 Data"}'),
        ("2024", 'analysis_2024: {path: "2024"}'),
        ("Clean.v2", "clean_v2: {path: Clean.v2}"),
        ("null", '"null": {path: "null"}'),
    ],
)
def test_init_suggests_a_declaration_that_holds(tmp_path: Path, name: str, declared: str) -> None:
    """A folder's name needn't be an id, nor its path a string as YAML reads it: the id is
    made of the name, lowercase with `_` for each run of other characters and a letter first,
    and the id and the path are quoted where YAML would read them otherwise. Pasted under
    `analyses`, the declaration suggested breaks no rule."""
    top = git_init(tmp_path / "top")
    assert astra("init", str(top)).exit_code == 0
    result = astra("init", str(top / name), "--json")
    (warning,) = json.loads(result.stdout)["warnings"]
    assert warning.endswith(f"such as `{declared}`.")
    with (top / "astra.yaml").open("a") as file:
        file.write(f"analyses:\n  {declared}\n")
    git(top, "add", "--all")
    assert api.validate(top).diagnostics == ()
    assert json.loads(astra("init", str(top / name), "--json").stdout)["warnings"] == []


def test_init_exits_2_for_a_file(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")
    assert astra("init", str(tmp_path / "file")).exit_code == 2


def test_init_makes_the_repository_where_git_knows_no_one_to_commit_as(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a user name and email, there is no first commit, and the repository is made
    all the same."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home" / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("EMAIL", "")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.delenv(f"GIT_{who}_NAME", raising=False)
        monkeypatch.delenv(f"GIT_{who}_EMAIL", raising=False)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.useConfigOnly")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    folder = tmp_path / "analysis"
    result = astra("init", str(folder))
    assert result.exit_code == 0 and "✓ created .git" in result.stdout
    assert (folder / ".git").is_dir() and (folder / "astra.yaml").is_file()
    assert astra("init", str(folder), "--check").exit_code == 0
