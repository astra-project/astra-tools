"""`astra gha [DIRECTORY] [--full] [--check] [--json]`: converge a repository's working tree
to verify its analysis on GitHub Actions with the ASTRA action, and show the action's badges
in its README, idempotently."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

import click

from astra.cli import FAILED, fail

if TYPE_CHECKING:
    from astra._internal.sources.git import Repository
    from astra._internal.sources.reader import WorktreeReader


@click.command("gha")
@click.argument("directory", default=".", type=click.Path(file_okay=False, path_type=Path))
@click.option(
    "--full",
    is_flag=True,
    help="Show three badges, validity, data and repository, in place of two: validity and FAIR.",
)
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Write nothing: report what would change, and exit 1 if anything would.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
def command(directory: Path, full: bool, check_only: bool, as_json: bool) -> None:
    """Set up the ASTRA action and badges for GitHub (idempotent).

    Writes, in the working tree, what astra-action asks of a repository: the workflow
    .github/workflows/astra.yml, which verifies the analysis at each push to the default branch
    and in each pull request, and publishes its badges from the default branch; and those
    badges, at the top of README.md, made where there is none. They are validity and FAIR, or,
    with --full, validity, data and repository. Safe to run again: what is there already is
    left as it is, old ASTRA badges are replaced, and the rest of the README is kept. Nothing
    is committed or pushed.

    DIRECTORY is a folder of the repository, the current folder by default; the files are at
    the top of the repository, which holds the analysis. The repository on GitHub is the one
    the remote origin names, or else the one remote on GitHub. The default branch is the one
    git knows of that remote (refs/remotes/<remote>/HEAD), or else the branch checked out.

    \b
    Examples:
        astra gha
        astra gha --full
        astra gha --check --json   # is it set up? (for scripts and agents)
    """
    from astra._internal.documents.github import WORKFLOW
    from astra._internal.documents.scaffold import write_text
    from astra._internal.sources.git import Repository
    from astra._internal.sources.reader import WorktreeReader
    from astra.errors import GitError

    writing = False
    try:
        if not directory.is_dir():
            fail(f"{directory} isn't a folder: give a folder of the repository")
        repo = Repository.discover(directory)
        if repo is None:
            fail(f"{directory} is in no git repository: an analysis is at the top of one")
        remote, repository = _remote(repo)
        branch = repo.default_branch(remote) or repo.branch() or "main"
        reader = WorktreeReader(repo.top, repo)
        entry = reader.stat("astra.yaml")
        if entry is None or entry.kind != "file":
            fail(f"{repo.top}, the top of the repository, holds no astra.yaml: run `astra init`")
        files, report = _converge(reader, repository, branch, full)
        if files and not check_only:
            if WORKFLOW in report["updated"] and repo.changed(WORKFLOW):
                fail(
                    f"{WORKFLOW} has changes that aren't committed, which writing it would "
                    "lose: commit them first, or set them aside (`git stash`)"
                )
            writing = True
            for path, text in files.items():
                write_text(repo.top / path, text, newline="")  # the README's line ends kept
    except GitError as error:
        fail(str(error))
    except OSError as error:
        fail(f"can't {'write' if writing else 'read'} {error.filename}: {error.strerror}")
    converged = not files
    if as_json:
        shown = {"repository": repository, "branch": branch, "converged": converged, **report}
        click.echo(json.dumps(shown, indent=2))
    elif converged:
        place = os.path.relpath(repo.top)
        click.echo(f"✓ {place} already has the ASTRA workflow and badges — nothing to do")
    elif check_only:
        for verb in ("create", "update"):
            for path in report[f"{verb}d"]:
                click.echo(f"  would {verb} {path}")
    else:
        for verb in ("created", "updated"):
            for path in report[verb]:
                click.echo(f"✓ {verb} {path}")
        click.echo(f"Commit and push them: the badges show once the workflow runs on {branch}.")
    if check_only and not converged:
        raise click.exceptions.Exit(FAILED)


def _remote(repo: Repository) -> tuple[str, str]:
    """The remote that names the repository on GitHub, with that repository, `OWNER/NAME`:
    `origin` where it is on GitHub, else the one remote that is."""
    from astra._internal.documents.github import repository

    named = {name: repository(url) for name, url in repo.remotes().items()}
    found = {name: each for name, each in named.items() if each is not None}
    if "origin" in found:
        return "origin", found["origin"]
    if len(found) == 1:
        ((name, each),) = found.items()
        return name, each
    if found:
        fail(
            f"the remotes {', '.join(sorted(found))} are all on GitHub, and none is origin: "
            "name the one to use origin (`git remote rename`)"
        )
    fail(
        "no remote of the repository is on GitHub, and the badges are the repository's there: "
        "add one (`git remote add origin https://github.com/OWNER/NAME`)"
    )


def _converge(
    reader: WorktreeReader, repository: str, branch: str, full: bool
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The files to write, each path from the top with its text, and the report of each path:
    `created`, `updated` or `unchanged`."""
    from astra._internal.documents import github

    readme = next((name for name in github.READMES if reader.stat(name) is not None), "README.md")
    shown = github.badges(repository, full=full)
    before = {github.WORKFLOW: _text(reader, github.WORKFLOW), readme: _text(reader, readme)}
    wanted = {
        github.WORKFLOW: github.workflow(branch),
        readme: github.with_badges(before[readme], repository.partition("/")[2], shown),
    }
    files: dict[str, str] = {}
    report: dict[str, list[str]] = {"created": [], "updated": [], "unchanged": []}
    for path, text in wanted.items():
        if before[path] == text:
            report["unchanged"].append(path)
            continue
        report["created" if before[path] is None else "updated"].append(path)
        files[path] = text
    return files, report


def _text(reader: WorktreeReader, path: str) -> str | None:
    """The text of the file at `path`; None where nothing is there. Stops with exit 2 where
    something else is, or the file isn't UTF-8."""
    entry = reader.stat(path)
    if entry is None:
        return None
    if entry.kind != "file":
        fail(f"{path} is a {entry.kind}, not a file: make it one, or take it away")
    try:
        return reader.read(path).decode("utf-8")
    except UnicodeDecodeError:
        fail(f"{path} isn't UTF-8 text")
