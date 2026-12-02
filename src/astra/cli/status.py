"""`astra status [PATH] [--for ID]... [--json]`: each result's status, and the evidence's, for a
request."""

from __future__ import annotations

from pathlib import Path

import click

from astra.cli import FAILED, environment, read, write_json


@click.command("status")
@click.argument("path", required=False, type=click.Path(file_okay=False, path_type=Path))
@click.option(
    "--for",
    "asked",
    multiple=True,
    metavar="ID",
    help="Ask for a result, by its id, or for what a switch takes in a universe "
    "(switches.s#u1). Repeat it to ask for more.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
def command(path: Path | None, asked: tuple[str, ...], as_json: bool) -> None:
    """Show how the results of the analysis stand.

    The analysis is the one at the top of the git repository that holds PATH, the current
    folder by default; a note says so where PATH is below the top. Each result is shown with its
    record's status, unchanged, stale or missing, and its bytes', present or absent, and why;
    then each evidence with the status of what it cites, and each input whose content isn't
    here. The records and bytes are those in the working tree.

    Bytes a large-file tool keeps are shown with the tool, and nothing is fetched. A result
    reads the same whether or not its own bytes are fetched, and so does one whose input isn't,
    with git-annex or Git LFS. An input kept by DVC must be pulled, or its results read stale.

    The request is each --for; by default, each result of the working tree, and each switch in
    a universe of the top, that nothing reads or names, and each result the working tree's
    evidence cites. A result the request doesn't require is marked optional or not required.

    With --json, the report is printed as `astra.api.status` gives it. Exits 0 when every
    required result is unchanged, and so is each evidence that cites only required results,
    and, with no --for, each that cites no result; 1 when one isn't or the analysis breaks a
    MUST, which is shown as `astra validate` shows it; and 2 where it can't be read or --for
    names nothing.
    """
    from astra._internal.analysis.requirements import requirements, unread
    from astra._internal.results.status import status
    from astra._internal.sources.remote import Remotes

    # One reading gives both: the text names each result's record from the analysis.
    resolved = read(path, remotes := Remotes(), as_json=as_json, err=as_json)
    analysis = resolved.analysis
    try:
        needed = requirements(analysis, asked or unread(analysis))
    except ValueError as error:
        raise click.BadParameter(str(error), param_hint="'--for'") from None
    with environment():
        report = status(resolved, remotes)
    if as_json:
        write_json(report.to_json())
    else:
        from astra.cli.text.status import show

        show(analysis, report, needed)
    required = set(needed.required)
    insights = {
        insight.ref: insight
        for each in analysis.analyses
        for insight in (*each.prior_insights, *each.findings)
    }
    states = [report.statuses[id_].state for id_ in needed.required]
    for evidence in report.evidence:
        cites = insights[evidence.insight].evidence[evidence.index].cites or ()
        # Evidence that cites no result is a sign of an incomplete astra.yaml: it fails the
        # check by default, but not a request, which it has nothing to do with.
        if required.issuperset(cites) if cites else not asked:
            states.append(evidence.state)
    if any(state != "unchanged" for state in states):
        raise click.exceptions.Exit(FAILED)
