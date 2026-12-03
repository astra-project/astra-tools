"""`astra init [DIRECTORY] [--check] [--json]`: converge a folder into a minimal
analysis, idempotently."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import click

from astra.cli import FAILED, environment, fail

if TYPE_CHECKING:
    from astra._internal.sources.git import Repository

GITIGNORE = """\
# ASTRA Analysis
__pycache__/
*.py[cod]
.venv/
.ipynb_checkpoints/
.DS_Store
"""
"""The `.gitignore` a new analysis gets."""


@click.command("init")
@click.argument("directory", default=".", type=click.Path(file_okay=False, path_type=Path))
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Report what would be created without writing anything; exit 1 if the scaffold is "
    "not converged.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the convergence report as JSON.")
def command(directory: Path, check_only: bool, as_json: bool) -> None:
    """Converge DIRECTORY into a minimal ASTRA analysis scaffold (idempotent).

    Safe to re-run at any time: creates whatever is missing (astra.yaml, .gitignore, a git
    repository) and never overwrites existing files. A folder that already holds an
    astra.yaml, or any other files, is adopted, not rejected. The astra.yaml is empty: a
    spec_version and a label; universes, when there are some, are written in it.

    DIRECTORY is the folder to converge (default: the current folder): the top of a git
    repository, or a folder no repository holds, where one is made. Below the top of a
    repository whose top holds an astra.yaml, it is the folder of a sub-analysis: no repository
    is made, and a note says how to declare it in the top's astra.yaml until a declaration
    names it. An analysis is at the top of its repository, so below a top that holds no
    astra.yaml DIRECTORY is refused (exit 2), and nothing is written.

    \b
    Examples:
        astra init my-analysis
        astra init --check --json   # is this folder scaffolded? (for scripts and agents)
    """
    from astra._internal.documents.scaffold import init_analysis, write_text
    from astra._internal.sources.git import Repository
    from astra.errors import GitError

    write = not check_only
    report: dict[str, list[str]] = {"created": [], "repaired": [], "unchanged": [], "warnings": []}
    try:
        existing = directory.resolve()
        while not existing.is_dir():  # a folder not made yet: the nearest one above
            existing = existing.parent
        held = Repository.discover(existing)
        below = held is not None and held.top.resolve() != directory.resolve()
        if held is not None and below and not (held.top / "astra.yaml").is_file():
            top = os.path.relpath(held.top)
            raise click.BadParameter(
                f"{directory} is below the top of the git repository at {top}, which holds no "
                f"astra.yaml, and an analysis is at the top of its repository: run `astra init "
                f"{top}` first, or name a folder that no repository holds.",
                param_hint="DIRECTORY",
            )
        if (directory / "astra.yaml").exists():
            report["unchanged"].append("astra.yaml")
        else:
            report["created"].append("astra.yaml")
            if write:
                init_analysis(directory)
        if (directory / ".gitignore").exists():
            report["unchanged"].append(".gitignore")
        else:
            report["created"].append(".gitignore")
            if write:
                write_text(directory / ".gitignore", GITIGNORE)
        if held is not None:
            report["unchanged"].append(".git")
        else:
            report["created"].append(".git")
            if write:
                Repository.init(directory)
                _first_commit(directory)
    except GitError as error:
        fail(str(error))
    except OSError as error:
        fail(f"can't write {error.filename}: {error.strerror}")
    if held is not None and below:
        with environment():
            report["warnings"] += _undeclared(held, directory)
    converged = not report["created"]
    if as_json:
        click.echo(json.dumps({"converged": converged, **report}, indent=2))
    elif check_only:
        if converged:
            click.echo(f"✓ {directory} is converged — nothing to do")
        for item in report["created"]:
            click.echo(f"  would create {item}")
    elif converged:
        click.echo(f"✓ {directory} already converged")
    else:
        for item in report["created"]:
            click.echo(f"✓ created {item}")
        click.echo(f"✓ Converged ASTRA analysis scaffold: {directory}")
    if not as_json:
        for warning in report["warnings"]:
            click.echo(f"Note: {warning}")
    if check_only and not converged:
        raise click.exceptions.Exit(FAILED)


def _undeclared(repo: Repository, directory: Path) -> list[str]:
    """What to say of `directory`, a folder below the top of `repo`, whose top holds an
    astra.yaml: nothing where a declaration of that analysis names it by `path` alone, in the
    working tree, as it is then a sub-analysis, or will be once its astra.yaml is there; else
    how to declare it. Nothing is fetched to tell."""
    from astra._internal.analysis.stack import bind
    from astra._internal.sources.reader import WorktreeReader
    from astra._internal.sources.remote import Remotes

    folder = directory.resolve().relative_to(repo.top.resolve()).as_posix()
    stack, _ = bind(WorktreeReader(repo.top, repo), remotes=Remotes(offline=True))
    if stack is not None and any(
        declaration.folder == folder and declaration.declared.commit is None
        for member in stack.analyses.values()
        if member.identity.commit == stack.root.commit
        for declaration in member.declarations.values()
    ):
        return []
    top = os.path.relpath(repo.top / "astra.yaml")
    declared = f"{_scalar(_id(directory.resolve().name))}: {{path: {_scalar(folder)}}}"
    return [
        f"no declaration names `{folder}`, so it is no part of the analysis yet: declare it "
        f"in {top}, under `analyses`, such as `{declared}`."
    ]


def _id(name: str) -> str:
    """An id made of a folder's name, as an id is written (`[a-z][a-z0-9_]*`): lowercase, each
    run of other characters one `_`, and `analysis_` before it where it doesn't start with a
    letter. `my-analysis` gives `my_analysis`, and `2024 Data` gives `analysis_2024_data`."""
    made = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
    if re.match(r"[a-z]", made):
        return made
    return f"analysis_{made}" if made else "analysis"


def _scalar(text: str) -> str:
    """`text`, an id or a path, as a YAML flow map holds it, a string: as it is where YAML
    reads it so, else in quotes (`2024`, `null`, `my data`)."""
    plain = re.fullmatch(r"[A-Za-z][\w.-]*(/[\w.-]+)*", text)
    return text if plain and text.lower() not in ("true", "false", "null") else json.dumps(text)


def _first_commit(directory: Path) -> None:
    """Commit what the new repository holds, as the user, where git can: a repository made
    without one is a repository all the same."""
    for args in (("add", "."), ("commit", "--quiet", "-m", "Initial ASTRA analysis structure")):
        if subprocess.run(["git", *args], cwd=directory, capture_output=True).returncode:
            return
