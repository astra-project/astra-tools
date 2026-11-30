"""astra-spec's conformance suite (`conformance/analyses/`): each analysis case, built and
compared as astra-spec's `conformance/README.md` says, gives the verdict its `expected.json`
gives; and each case with a `check-run.py`, built by a runner on `astra.api`, leaves the files
its script asks for. Its documents are `test_fixtures.py`'s."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from astra import api
from tests.spec import SPEC

ANALYSES = SPEC / "conformance" / "analyses"
CASES = sorted(ANALYSES.glob("[0-9]*"))


def environment(place: Path) -> dict[str, str]:
    """What a case's git commands and `setup.sh` run with, `place` being the working folder's
    parent: `PATH` and the README's variables only."""
    (place / "home").mkdir()
    (place / "remotes").mkdir()
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(place / "home"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "ASTRA conformance",
        "GIT_COMMITTER_NAME": "ASTRA conformance",
        "GIT_AUTHOR_EMAIL": "conformance@astra.invalid",
        "GIT_COMMITTER_EMAIL": "conformance@astra.invalid",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        "GIT_CEILING_DIRECTORIES": str(place),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "protocol.file.allow",
        "GIT_CONFIG_VALUE_0": "always",
        "ASTRA_CASE_REMOTES": str(place / "remotes"),
    }


def build(case: Path, place: Path) -> Path:
    """The working folder of `case`, built in the empty folder `place`: its files copied in,
    then its `setup.sh` run there, or else one commit of every file."""
    work = place / "work"
    shutil.copytree(case / "files", work, symlinks=True)
    setup = case / "setup.sh"
    commands = (
        [["sh", "-eu", str(setup)]]
        if setup.is_file()
        else [["git", "init"], ["git", "add", "--all"], ["git", "commit", "--message", "files"]]
    )
    env = environment(place)
    for command in commands:
        process = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True)
        assert process.returncode == 0, process.stderr
    return work


def matches(entry: dict[str, str], found: tuple[str, str, str]) -> bool:
    """Whether a diagnostic, as its code, file and pointer, is one that `entry` of `must_report`
    asks for: its code, and its file and pointer where the entry gives them. A file read at a
    commit is named as in the working tree, from the top of its repository."""
    keys = ("code", "file", "pointer")
    return all(entry.get(key, value) == value for key, value in zip(keys, found, strict=True))


def test_the_cases_are_found() -> None:
    assert len(CASES) >= 3


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.relative_to(ANALYSES).as_posix())
def test_a_case_gives_its_verdict(
    case: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Validated in a cache of its own (`conftest.cache`), with git looking for no repository
    above the working folder."""
    expected = json.loads((case / "expected.json").read_text("utf-8"))
    work = build(case, tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    report = api.validate(work / expected.get("root", "."))
    found = [(d.code, d.location.file, d.location.pointer) for d in report.diagnostics]
    assert report.valid == expected["valid"], found
    unmatched = [
        entry
        for entry in expected.get("must_report", [])
        if not any(matches(entry, diagnostic) for diagnostic in found)
    ]
    assert unmatched == [], found
    assert [d for d in found if d[0] in expected.get("must_not_report", [])] == []


RUNS = sorted(ANALYSES.glob("[0-9]*/check-run.py"))

COMMITS = ".runner/commits"
"""Where the runner below gives a recipe the files of another commit (`api.resolve`)."""


def digest(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return f"sha256:{hashlib.sha256(data).hexdigest()}", len(data)


def run(work: Path) -> None:
    """Build every result in scope of the analysis at the top of `work`, as the least of
    runners would: each recipe run in the folder of the analysis that declares its output, and
    its record written with what `astra.api` gives. The bytes of a result from a commit are
    got from git, and given to the recipes that read them under `COMMITS`, which is removed
    once all is built."""
    analysis = api.resolve(work, commits=COMMITS)
    assert analysis.head is not None
    folders = {each.key: each.folder for each in analysis.analyses}
    files = {each.ref: work / each.path for one in analysis.analyses for each in one.inputs}
    for result in analysis.results:
        if result.commit is None:
            files[result.id] = work / result.file_path
            continue
        files[result.id] = work / COMMITS / result.commit.id / result.file_path
        shown = subprocess.run(
            ["git", "-C", str(work), "show", f"{result.commit.id}:{result.file_path}"],
            capture_output=True,
            check=True,
        )
        files[result.id].parent.mkdir(parents=True)
        files[result.id].write_bytes(shown.stdout)
    for result in analysis.results:  # each comes after every result it reads
        if result.commit is not None:
            continue
        assert result.command is not None, result.id
        read = tuple(
            api.RecordedInput(source.entry, *digest(files[source.input or source.result or ""]))
            for source in result.inputs
        )
        folder = work / folders[".".join(result.output.split(".")[:-2])]
        files[result.id].parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(result.command, shell=True, cwd=folder, check=True)
        generation = api.Generation(
            analysis.head,
            api.Environment("urn:example:posix"),
            api.Runner("astra-tools-tests", "1"),
            read,
        )
        api.write_record(work, result, *digest(files[result.id]), generation)
    shutil.rmtree(work / ".runner", ignore_errors=True)


@pytest.mark.parametrize("script", RUNS, ids=lambda script: script.parent.name)
def test_a_case_built_by_a_runner_leaves_what_its_script_asks_for(
    script: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Results and records are where the specification puts them (Results *place*): in the
    folder of the analysis that declares each output, under the output's id. Each script asks
    for a result of the root, which every result in scope is read by; and once built, every
    result is `unchanged`."""
    work = build(script.parent, tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    run(work)
    checked = subprocess.run(
        [sys.executable, str(script)], cwd=work, capture_output=True, text=True, check=False
    )
    assert checked.returncode == 0, checked.stderr
    assert {status.state for status in api.status(work).statuses.values()} == {"unchanged"}
