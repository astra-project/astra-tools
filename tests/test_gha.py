"""`astra gha`: the workflow and the badges it writes in the working tree, and that it
writes them once."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner, Result
from ruamel.yaml import YAML

from astra._internal.documents import github
from astra.cli import main
from tests.conftest import git, repository

URL = "https://github.com/owner/name.git"
VALIDITY, FAIR = github.badges("owner/name", full=False)
_, DATA, REPO = github.badges("owner/name", full=True)


def astra(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


# --- what is written ---


@pytest.mark.parametrize(
    ("url", "named"),
    [
        ("https://github.com/owner/name", "owner/name"),
        ("https://github.com/owner/name.git", "owner/name"),
        ("https://github.com/owner/name/", "owner/name"),
        ("https://token@github.com/owner/name.git", "owner/name"),
        ("git@github.com:owner/name.git", "owner/name"),
        ("ssh://git@github.com/owner/name.git", "owner/name"),
        ("ssh://git@github.com:22/owner/name", "owner/name"),
        ("git://github.com/owner/name.git", "owner/name"),
        ("https://github.com/owner/owner.github.io.git", "owner/owner.github.io"),
        ("https://gitlab.com/owner/name.git", None),
        ("https://github.com/owner", None),
        ("/srv/git/name.git", None),
    ],
)
def test_the_repository_a_url_names(url: str, named: str | None) -> None:
    assert github.repository(url) == named


def test_the_badges_are_astra_actions() -> None:
    """As astra-action's README gives them: an image of the branch `astra-badges`, as a link
    to the workflow's runs."""
    runs = "(https://github.com/owner/name/actions/workflows/astra.yml)"
    assert VALIDITY == (
        f"[![ASTRA validity](https://github.com/owner/name/raw/astra-badges/validity.svg)]{runs}"
    )
    assert FAIR == f"[![ASTRA FAIR](https://github.com/owner/name/raw/astra-badges/fair.svg)]{runs}"
    assert DATA == f"[![ASTRA data](https://github.com/owner/name/raw/astra-badges/data.svg)]{runs}"
    assert REPO == (
        f"[![ASTRA repository](https://github.com/owner/name/raw/astra-badges/repo.svg)]{runs}"
    )


@pytest.mark.parametrize(
    ("names", "found"),
    [
        ([], "README.md"),
        (["astra.yaml", "README.rst"], "README.md"),
        (["readme.md"], "readme.md"),
        (["README.MD", "notes.md"], "README.MD"),
        (["readme.md", "README.md"], "README.md"),
    ],
)
def test_the_readme_is_found_whatever_its_case(names: list[str], found: str) -> None:
    """As GitHub finds it, so that no second README is made beside it: on a file system that
    ignores case, it would be written over."""
    assert github.readme(names) == found


@pytest.mark.parametrize(
    "branch", ["main", "master", "release/1.0", "on", "no", "2024", "1.0", "a b", "x:y", "é"]
)
def test_the_workflow_runs_on_the_default_branch(branch: str) -> None:
    """It runs astra-action, as the Marketplace lists it, after a checkout of the whole history,
    at each push to `branch`, read as the string it is whatever its name, and in each pull
    request; it publishes the badges from the default branch alone."""
    read = YAML(typ="safe").load(github.workflow(branch))
    assert read["on"] == {"push": {"branches": [branch]}, "pull_request": None}
    assert read["jobs"] == {
        "astra": {
            "runs-on": "ubuntu-latest",
            "permissions": {"contents": "write"},
            "steps": [
                {
                    "uses": "actions/checkout@v7",
                    "with": {
                        "fetch-depth": 0,
                        "submodules": "recursive",
                        "persist-credentials": False,
                    },
                },
                {
                    "uses": "astra-project/astra-action@v1",
                    "with": {
                        "badges": "${{ github.ref == format('refs/heads/{0}', "
                        "github.event.repository.default_branch) }}"
                    },
                },
            ],
        }
    }


BADGES = (VALIDITY, FAIR)
SHOWN = f"{VALIDITY}\n{FAIR}\n"

CASES = {
    "none": (None, f"# name\n\n{SHOWN}"),
    "after the title": ("# Title\n\nText.\n", f"# Title\n\n{SHOWN}\nText.\n"),
    "after a title right above the text": ("# Title\nText.\n", f"# Title\n\n{SHOWN}\nText.\n"),
    "after a title alone": ("# Title", f"# Title\n\n{SHOWN}"),
    "after an underlined title": (
        "Title\n=====\n\nText.\n",
        f"Title\n=====\n\n{SHOWN}\nText.\n",
    ),
    "at the top, without a title": ("Text.\n", f"{SHOWN}\nText.\n"),
    "at the top, below blank lines": ("\n\nText.\n", f"{SHOWN}\nText.\n"),
    "in an empty one": ("", SHOWN),
    "in place of the old ones": (
        "# T\n\n[![CI](ci.svg)](ci)\n"
        "[![ASTRA data](https://github.com/old/repo/raw/astra-badges/data.svg)](x)\n"
        "![ASTRA](https://raw.githubusercontent.com/old/repo/astra-badges/repo.svg?v=1)\n"
        "\nText.\n",
        f"# T\n\n[![CI](ci.svg)](ci)\n{SHOWN}\nText.\n",
    ),
    "wherever the first old one was, and none elsewhere": (
        "# T\n\n![ASTRA](https://github.com/o/r/raw/astra-badges/fair.svg)\n\nText.\n\n"
        "![ASTRA](https://github.com/o/r/raw/astra-badges/validity.svg)\n",
        f"# T\n\n{SHOWN}\nText.\n\n",
    ),
    "after the other badges of a line": (
        "# T\n\n[![CI](ci.svg)](ci) ![A](https://github.com/o/r/raw/astra-badges/data.svg) "
        "[![PyPI](p.svg)](p)\n",
        f"# T\n\n[![CI](ci.svg)](ci) [![PyPI](p.svg)](p)\n{SHOWN}",
    ),
    "before the other badges of a line they start": (
        "# T\n\n![A](https://github.com/o/r/raw/astra-badges/data.svg) [![CI](ci.svg)](ci)",
        f"# T\n\n{SHOWN}[![CI](ci.svg)](ci)",
    ),
    "outside a fenced block of code": (
        "# T\n\n```markdown\n![A](https://github.com/o/r/raw/astra-badges/data.svg)\n```\n",
        f"# T\n\n{SHOWN}\n```markdown\n![A](https://github.com/o/r/raw/astra-badges/data.svg)\n"
        "```\n",
    ),
    "with the line ends of the README": (
        "# Title\r\n\r\nText.\r\n",
        f"# Title\r\n\r\n{VALIDITY}\r\n{FAIR}\r\n\r\nText.\r\n",
    ),
}


@pytest.mark.parametrize(("readme", "shown"), CASES.values(), ids=CASES.keys())
def test_the_badges_in_a_readme(readme: str | None, shown: str) -> None:
    """Put where the old ones were, else after the title, and given back unchanged."""
    assert github.with_badges(readme, "name", BADGES) == shown
    assert github.with_badges(shown, "name", BADGES) == shown


def test_three_badges_replace_two_and_two_three() -> None:
    two = github.with_badges("# T\n\nText.\n", "name", BADGES)
    three = github.with_badges(two, "name", (VALIDITY, DATA, REPO))
    assert three == f"# T\n\n{VALIDITY}\n{DATA}\n{REPO}\n\nText.\n"
    assert github.with_badges(three, "name", BADGES) == two


# --- the command ---


def project(top: Path, files: dict[str, str] | None = None, url: str | None = URL) -> Path:
    """A repository at `top` whose top holds an analysis and `files`, committed, with the
    remote `origin` at `url`."""
    work = repository(top, {"astra.yaml": 'spec_version: "0.1.0"\n', **(files or {})})
    if url is not None:
        git(work, "remote", "add", "origin", url)
    return work


def branch(work: Path) -> str:
    """The branch checked out in the working tree `work`."""
    return git(work, "branch", "--show-current").strip()


def test_gha_writes_the_workflow_and_the_badges_once(tmp_path: Path) -> None:
    work = project(tmp_path / "work", {"README.md": "# Name\n\nText.\n"})
    result = astra("gha", str(work))
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        f"✓ created {github.WORKFLOW}",
        "✓ updated README.md",
        f"Commit and push them: the badges show once the workflow runs on {branch(work)}.",
    ]
    assert (work / "README.md").read_text() == f"# Name\n\n{SHOWN}\nText.\n"
    assert (work / github.WORKFLOW).read_text() == github.workflow(branch(work))
    assert git(work, "log", "--format=%s") == "stack\n"  # nothing is committed
    again = astra("gha", str(work / ".github"))
    assert (again.exit_code, again.stdout) == (
        0,
        f"✓ {os.path.relpath(work)} already has the ASTRA workflow and badges — nothing to do\n",
    )


def test_gha_check_writes_nothing_and_json_reports(tmp_path: Path) -> None:
    work = project(tmp_path / "work", {"README.md": "# Name\n"})
    result = astra("gha", str(work), "--check")
    assert (result.exit_code, result.stdout) == (
        1,
        f"  would create {github.WORKFLOW}\n  would update README.md\n",
    )
    reported = astra("gha", str(work), "--check", "--json")
    assert reported.exit_code == 1
    assert json.loads(reported.stdout) == {
        "repository": "owner/name",
        "branch": branch(work),
        "converged": False,
        "created": [github.WORKFLOW],
        "updated": ["README.md"],
        "unchanged": [],
    }
    assert not (work / ".github").exists()
    assert (work / "README.md").read_text() == "# Name\n"
    assert astra("gha", str(work)).exit_code == 0
    done = astra("gha", str(work), "--check", "--json")
    assert done.exit_code == 0
    assert json.loads(done.stdout)["converged"] is True
    assert json.loads(done.stdout)["unchanged"] == [github.WORKFLOW, "README.md"]


def test_gha_switches_between_two_and_three_badges(tmp_path: Path) -> None:
    work = project(tmp_path / "work", {"README.md": "# Name\n\nText.\n"})
    assert astra("gha", str(work), "--full").exit_code == 0
    shown = f"# Name\n\n{VALIDITY}\n{DATA}\n{REPO}\n\nText.\n"
    assert (work / "README.md").read_text() == shown
    result = astra("gha", str(work), "--json")
    assert json.loads(result.stdout)["updated"] == ["README.md"]
    assert (work / "README.md").read_text() == f"# Name\n\n{SHOWN}\nText.\n"


def test_gha_runs_on_the_default_branch_of_the_remote(tmp_path: Path) -> None:
    """The one git knows of the remote, as a clone left it, not the branch checked out."""
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--quiet", "--bare", str(remote))
    git(remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
    seed = project(tmp_path / "seed", url=None)
    git(seed, "push", "--quiet", str(remote), "HEAD:refs/heads/trunk")
    work = tmp_path / "work"
    git(tmp_path, "clone", "--quiet", str(remote), str(work))
    git(work, "remote", "set-url", "origin", "git@github.com:owner/name.git")
    git(work, "switch", "--quiet", "-c", "feature")
    assert astra("gha", str(work)).exit_code == 0
    assert (work / github.WORKFLOW).read_text() == github.workflow("trunk")


def test_gha_makes_a_readme_and_keeps_line_ends(tmp_path: Path) -> None:
    work = project(tmp_path / "work")
    assert astra("gha", str(work)).exit_code == 0
    assert (work / "README.md").read_text() == f"# name\n\n{SHOWN}"
    (work / "README.md").write_bytes(b"# T\r\n\r\nText.\r\n")
    assert astra("gha", str(work)).exit_code == 0
    assert (work / "README.md").read_bytes() == (
        f"# T\r\n\r\n{VALIDITY}\r\n{FAIR}\r\n\r\nText.\r\n".encode()
    )


def test_gha_finds_a_readme_by_another_case(tmp_path: Path) -> None:
    work = project(tmp_path / "work", {"ReadMe.md": "# T\n"})
    assert astra("gha", str(work)).exit_code == 0
    assert (work / "ReadMe.md").read_text() == f"# T\n\n{SHOWN}"
    assert {path.name for path in work.iterdir()} == {".git", ".github", "astra.yaml", "ReadMe.md"}


def test_gha_never_writes_over_uncommitted_changes(tmp_path: Path) -> None:
    work = project(tmp_path / "work", {github.WORKFLOW: "name: mine\n"})
    (work / github.WORKFLOW).write_text("name: mine, changed\n")
    result = astra("gha", str(work))
    assert result.exit_code == 2
    assert "changes that aren't committed" in result.stderr
    assert (work / github.WORKFLOW).read_text() == "name: mine, changed\n"
    assert not (work / "README.md").exists()
    git(work, "commit", "--quiet", "--all", "--message", "mine")
    assert astra("gha", str(work)).exit_code == 0
    assert (work / github.WORKFLOW).read_text() == github.workflow(branch(work))


@pytest.mark.parametrize(
    ("remotes", "said"),
    [
        ({}, "no remote of the repository is on GitHub"),
        ({"origin": "https://gitlab.com/owner/name.git"}, "no remote of the repository"),
        (
            {"one": "https://github.com/a/b", "two": "https://github.com/c/d"},
            "the remotes one, two are all on GitHub, and none is origin",
        ),
    ],
)
def test_gha_needs_one_remote_on_github(tmp_path: Path, remotes: dict[str, str], said: str) -> None:
    work = project(tmp_path / "work", url=None)
    for name, url in remotes.items():
        git(work, "remote", "add", name, url)
    result = astra("gha", str(work))
    assert result.exit_code == 2
    assert said in result.stderr
    assert not (work / ".github").exists()


def test_gha_picks_the_one_remote_on_github(tmp_path: Path) -> None:
    work = project(tmp_path / "work", url="https://gitlab.com/owner/name.git")
    git(work, "remote", "add", "hub", "https://github.com/other/one")
    result = astra("gha", str(work), "--check", "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout)["repository"] == "other/one"


def test_gha_needs_an_analysis(tmp_path: Path) -> None:
    work = repository(tmp_path / "work", {"README.md": "# T\n"})
    git(work, "remote", "add", "origin", URL)
    result = astra("gha", str(work))
    assert result.exit_code == 2
    assert "holds no astra.yaml: run `astra init`" in result.stderr
    assert (work / "README.md").read_text() == "# T\n"


def test_gha_outside_a_repository(outside: Path) -> None:
    """The folder of an analysis in no repository is refused, as is a folder of nothing."""
    empty = astra("gha", str(outside))
    assert empty.exit_code == 2
    assert "has no astra.yaml file" in empty.stderr
    (outside / "astra.yaml").write_text('spec_version: "0.1.0"\n')
    result = astra("gha", str(outside))
    assert result.exit_code == 2
    assert "is in no git repository" in result.stderr
    assert sorted(path.name for path in outside.iterdir()) == ["astra.yaml"]
