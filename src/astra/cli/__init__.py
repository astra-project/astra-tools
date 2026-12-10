"""The `astra` command line. Each command is a module of its own, imported when
it is run, which imports only click until then: `astra --help` loads no library.

The commands that read an analysis read the one at the top of the git repository that holds
the folder they are given, and say so in a note where that folder is below the top (`note`).

Exit codes: 0; 1 when `validate` finds an error or no `astra.yaml` under the current folder,
`status` a result that isn't `unchanged`, `info`, `view`, `status` and `history` an
analysis that breaks a `MUST`, `history` nothing in git of what it is asked for, a `paper`
command a paper or a quote that isn't there, or `init --check` or `gha --check` something
to change; 2 for a usage error, a broken environment or an internal error; 141, quietly, where
what reads the output stops reading it, as `head` does.

Where there is no analysis, the code is each command's: 1 in a repository whose top holds no
`astra.yaml`, an analysis that breaks a `MUST` (`MISSING_TOP_ANALYSIS`), and 2 for a folder in
no repository that holds none, as nothing is there to judge (`environment`).
"""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import sys
import traceback
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NoReturn

import click

if TYPE_CHECKING:
    from astra._internal.analysis.resolve import Resolved
    from astra._internal.analysis.stack import Stack
    from astra._internal.sources.reader import Reader
    from astra._internal.sources.remote import Remotes
    from astra.model.validation_report import ValidationReport

COMMANDS = MappingProxyType(
    {
        "status": "astra.cli.status",
        "gha": "astra.cli.gha",
        "guide": "astra.cli.guide",
        "history": "astra.cli.history",
        "info": "astra.cli.info",
        "init": "astra.cli.init",
        "paper": "astra.cli.paper",
        "schema": "astra.cli.schema",
        "spec": "astra.cli.spec",
        "validate": "astra.cli.validate",
        "view": "astra.cli.view",
    }
)
"""Each command, by name, with the module whose `command` it is."""

FAILED = 1
USAGE = 2
CLOSED = 141  # as a command stopped by SIGPIPE, the shell's 128 + 13


class _Astra(click.Group):
    def list_commands(self, ctx: click.Context) -> list[str]:
        return sorted(COMMANDS)

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        if cmd_name not in COMMANDS:
            return None
        command: click.Command = importlib.import_module(COMMANDS[cmd_name]).command
        return command

    def invoke(self, ctx: click.Context) -> Any:
        """Run the command; an exception none of them expects is an internal error (exit 2)."""
        try:
            return super().invoke(ctx)
        except (click.ClickException, click.exceptions.Exit, click.Abort):
            raise
        except BrokenPipeError:
            # What reads the output stopped reading it, as `head` does: end quietly. Standard
            # output now leads nowhere, so that Python's last flush of it fails on nothing.
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            raise click.exceptions.Exit(CLOSED) from None
        except Exception as error:
            if os.environ.get("ASTRA_DEBUG"):
                traceback.print_exception(error)
            click.echo(f"astra: internal error: {type(error).__name__}: {error}", err=True)
            click.echo("This is a bug in astra-tools: please report it.", err=True)
            raise click.exceptions.Exit(USAGE) from None


def fail(message: str) -> NoReturn:
    """Stop with `astra: <message>` and exit 2: the environment is broken, not the analysis."""
    click.echo(f"astra: {message}", err=True)
    raise click.exceptions.Exit(USAGE)


@contextlib.contextmanager
def environment() -> Iterator[None]:
    """Stop with exit 2 where the analysis can't be read: there is none, git or the cache can't
    be used, or a file can't be read. An output that is closed is no file that can't be read:
    it is the command line's to end on (`_Astra.invoke`)."""
    from astra.errors import CacheError, GitError, NoAnalysisError

    try:
        yield
    except (NoAnalysisError, CacheError, GitError) as error:
        fail(str(error))
    except BrokenPipeError:
        raise
    except OSError as error:
        fail(f"can't read {error.filename}: {error.strerror}")


def note(reader: Reader, asked: str, stack: Stack | None, doing: str = "validating") -> str | None:
    """Where `asked`, the folder a command was given as a path from the top of the repository
    `reader` reads, isn't that top, the note that says what the folder is: the folder of one of
    the sub-analyses of `stack`, the stack read there; one whose `astra.yaml` no declaration
    reaches, so that isn't validated; or one that holds no `astra.yaml`. Where `stack` is None,
    the top can't be read, so what declares the folder isn't known and the note doesn't say.
    Then that the command is `doing` its work on the analysis at the top, named by its path
    from the current folder unless it is the current folder. None for the top itself."""
    if asked == "":
        return None
    from astra._internal.analysis.stack import Identity

    assert reader.repo is not None  # outside a repository, the folder is the top
    entry = reader.stat(f"{asked}/astra.yaml")
    found = entry is not None and entry.kind == "file"
    if stack is not None and Identity(asked) in stack.analyses:
        what = f"`{asked}` is a sub-analysis; "
    elif found and stack is None:
        what = ""
    elif found:
        what = f"no declaration reaches `{asked}/astra.yaml`, so it isn't validated; "
    else:
        what = f"`{asked}` holds no astra.yaml; "
    top = os.path.relpath(reader.repo.top)
    where = "" if top == "." else f", `{top}`"
    return f"Note: {what}{doing} the analysis at the top of the repository{where}."


def read(
    path: Path | None, remotes: Remotes | None = None, *, as_json: bool, err: bool
) -> Resolved:
    """The analysis that `astra.api.resolve` reads from `path`, resolved, after the note on
    `path` (`note`), printed to stderr where `err`. Where it breaks a `MUST`, stops with its
    report, as `astra validate` prints it, or as JSON where `as_json`, and exit 1; and with exit
    2 where it can't be read."""
    from astra._internal.analysis.resolve import resolve
    from astra._internal.analysis.validate import validated
    from astra._internal.sources.reader import worktree
    from astra._internal.sources.remote import Remotes

    with environment():
        reader, asked = worktree(path)
        report, context = validated(reader, remotes or Remotes())
    said = note(reader, asked, None if context is None else context.stack, "reading")
    if said is not None:
        click.echo(said, err=err)
    if not report.valid:
        write_report(report, as_json)
        raise click.exceptions.Exit(FAILED)
    assert context is not None  # a valid analysis has a stack
    with environment():
        return resolve(context)


def write_report(report: ValidationReport, as_json: bool) -> None:
    """Print a validation report as text or, `as_json`, as JSON."""
    if as_json:
        write_json(report.to_json())
    else:
        from astra.cli.text.validate import show

        show(report)


def write_json(document: Any) -> None:
    """Print `document` as JSON, indented."""
    click.echo(json.dumps(document, indent=2, ensure_ascii=False))


main = click.version_option(package_name="astra-tools")(
    _Astra("astra", help="Validate ASTRA analyses, show their stacks, and read the specification.")
)
