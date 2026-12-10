"""`astra gha [DIRECTORY] [--full] [--check] [--json]`: converge a repository's working tree
to verify its analysis on GitHub Actions with the ASTRA action, and show the action's badges
in its README, idempotently."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import click

from astra.cli import FAILED, environment, fail, write_json

if TYPE_CHECKING:
    from astra._internal.sources.git import Repository
    from astra._internal.sources.reader import Reader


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
    from astra._internal.sources.reader import worktree

    with environment():
        reader, _ = worktree(directory)
        repo = reader.repo
        if repo is None:
            fail(f"{directory} is in no git repository: an analysis is at the top of one")
        remote, repository = _remote(repo)
        branch = repo.default_branch(remote) or repo.branch() or "main"
        entry = reader.stat("astra.yaml")
        if entry is None or entry.kind != "file":
            fail(f"{repo.top}, the top of the repository, holds no astra.yaml: run `astra init`")
        files, report = _converge(reader, repo.top, repository, branch, full)
        if not check_only and WORKFLOW in report["updated"] and repo.changed(WORKFLOW):
            fail(
                f"{WORKFLOW} has changes that aren't committed, which writing it would lose: "
                "commit them first, or set them aside (`git stash`)"
            )
    if not check_only:
        from astra._internal.documents.scaffold import write_text

        try:
            for path, text in files.items():
                write_text(repo.top / path, text, newline="")  # the README's line ends kept
        except OSError as error:
            fail(f"can't write {error.filename}: {error.strerror}")
    converged = not files
    if as_json:
        write_json({"repository": repository, "branch": branch, "converged": converged, **report})
    elif converged:
        place = os.path.relpath(repo.top)
        click.echo(f"✓ {place} already has the ASTRA workflow and badges — nothing to do")
    else:
        for verb in ("created", "updated"):
            for path in report[verb]:
                click.echo(f"  would {verb[:-1]} {path}" if check_only else f"✓ {verb} {path}")
        if not check_only:
            click.echo(f"Commit and push them: the badges show once the workflow runs on {branch}.")
    if check_only and not converged:
        raise click.exceptions.Exit(FAILED)


def _remote(repo: Repository) -> tuple[str, str]:
    """The remote that names the repository on GitHub, with that repository, `OWNER/NAME`:
    `origin` where it is on GitHub, else the one remote that is."""
    from astra._internal.documents.github import repository

    found = {name: named for name, url in repo.remotes().items() if (named := repository(url))}
    if "origin" in found:
        return "origin", found["origin"]
    if len(found) == 1:
        return next(iter(found.items()))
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
    reader: Reader, top: Path, repository: str, branch: str, full: bool
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The files to write, each path from `top`, the top of the working tree `reader` reads, with
    its text, and the report of each path: `created`, `updated` or `unchanged`."""
    from astra._internal.documents import github

    readme = github.readme(os.listdir(top))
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


def _text(reader: Reader, path: str) -> str | None:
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
