"""Text output, through rich: the one package of astra-tools that imports it. rich leaves
colour out where `NO_COLOR` is set, or where the output isn't a terminal."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import groupby
from types import MappingProxyType

from rich.console import Console
from rich.table import Table
from rich.text import Text

from astra.model.diagnostic import Diagnostic, Level, Location

__all__ = ["Table", "by_file", "console", "file_named", "rule_line"]

_LEVELS = MappingProxyType({"error": "bold red", "warning": "yellow", "note": "cyan"})


class _Console(Console):
    """A console that leaves a closed output to the command line (`astra.cli`), as `click.echo`
    does: rich's own ends the command there with exit 1, the code of a check that failed."""

    def on_broken_pipe(self) -> None:
        raise BrokenPipeError


def console() -> Console:
    """A console on stdout, which highlights nothing it isn't asked to."""
    return _Console(highlight=False, soft_wrap=True)


def file_named(location: Location) -> str:
    """A location's file, and, for one read at a commit, the commit and the remote it came
    from."""
    if location.commit is None:
        return location.file
    source = "" if location.url is None else f" from {location.url}"
    return f"{location.file} at {location.commit}{source}"


def rule_line(location: Location, level: Level, code: str, message: str) -> Text:
    """A diagnostic, as `line:col level CODE message` under its file."""
    line = Text("  ")
    if location.line is not None:
        line.append(f"{location.line}:{location.column} ")
    line.append(level, style=_LEVELS[level])
    line.append(f" {code}", style="bold")
    line.append(f" {message}")
    return line


def by_file(out: Console, diagnostics: Iterable[Diagnostic]) -> None:
    """Print `diagnostics`, in order of place, grouped by file, each as `rule_line` gives it."""
    for file, grouped in groupby(diagnostics, key=lambda d: file_named(d.location)):
        out.print(Text(file, style="bold"))
        for d in grouped:
            out.print(rule_line(d.location, d.level, d.code, d.message))
