"""`astra status [PATH] [--all] [--json]`: each result's status, and the evidence's."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from astra.cli import FAILED, environment, read, write_json


@click.command("status")
@click.argument("path", required=False, type=click.Path(file_okay=False, path_type=Path))
@click.option("--all", "every", is_flag=True, help="Check every result, with a record or not.")
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
def command(path: Path | None, every: bool, as_json: bool) -> None:
    """Show how the results of the analysis stand.

    The analysis is the one at the top of the git repository that holds PATH, the current
    folder by default; a note says so where PATH is below the top. Each result that has a record
    is shown with its record's status, unchanged, stale or missing, and its bytes', present or
    absent, and why; then each evidence with the status of what it cites, and each input whose
    content isn't here. The records and bytes are those in the working tree. A result with no
    record is left out, and counted at the end; with --all, it is shown too, as missing.

    Bytes a large-file tool keeps, git-annex or Git LFS, are shown with the tool, and nothing
    is fetched. A result reads the same whether or not its own bytes are fetched, and so does
    one whose input isn't, where what stands in for the input gives its hash: a Git LFS
    pointer, or a git-annex key of a SHA-256 backend. Not every git-annex link gives one: an
    input with a key of another backend, such as DataLad's default MD5E, must be fetched, or
    its results read stale.

    With --json, the report is printed as `astra.api.status` gives it: every result, one with
    no record too, as missing, with --all or without. Exits 0 when every result checked, each
    with a record or, with --all, every one, and every evidence is unchanged, 1 when one isn't
    or the analysis breaks a MUST, which is shown as `astra validate` shows it, and 2 where it
    can't be read.
    """
    from astra._internal.results.status import status
    from astra._internal.sources.remote import Remotes

    # One reading gives both: the text names each result's record from the analysis.
    resolved = read(path, remotes := Remotes(), as_json=as_json, err=as_json)
    with environment():
        report = status(resolved, remotes)
    checked = report
    if not every:  # a result is checked where it has a record (MISSING_RECORD)
        recorded = {
            id: each
            for id, each in report.statuses.items()
            if all(broken.code != "MISSING_RECORD" for broken in each.why)
        }
        checked = replace(report, statuses=recorded)
    if as_json:  # what `astra.api.status` gives, whole: no shape of the command's own
        write_json(report.to_json())
    else:
        from astra.cli.text.status import show

        show(resolved.analysis, checked)
    states = [each.state for each in checked.statuses.values()]
    states += [evidence.state for evidence in checked.evidence]
    if any(state != "unchanged" for state in states):
        raise click.exceptions.Exit(FAILED)
