"""`astra validate [FILE] [-e|--verify-evidence] [--skip-evidence] [--json] [--offline]`: the
validator's report, for the analysis at the top of a repository, or for each one an
`astra.yaml` under the current folder is in."""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from astra.cli import FAILED, environment, note, write_json

if TYPE_CHECKING:
    from astra._internal.analysis.stack import Identity, Stack
    from astra._internal.documents.document import Insight
    from astra._internal.sources.reader import Reader
    from astra.model.diagnostic import Diagnostic

SKIPPED = frozenset({"node_modules", "venv", "__pycache__", "results"})
"""Folders the search for analyses doesn't enter, beside hidden ones: vendored code, and the
results an analysis makes."""


@click.command("validate")
@click.argument("file", required=False, type=click.Path(exists=True, path_type=Path))
@click.option(
    "-e",
    "--verify-evidence",
    is_flag=True,
    help="Verify evidence quotes (in prior_insights and findings) exist in source papers "
    "(requires papers to be cached)",
)
@click.option(
    "--skip-evidence",
    is_flag=True,
    help="Skip evidence verification even if prior insights or findings are present",
)
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
@click.option("--offline", is_flag=True, help="Fetch nothing: use only the commits fetched before.")
def command(
    file: Path | None, verify_evidence: bool, skip_evidence: bool, as_json: bool, offline: bool
) -> None:
    """Validate an ASTRA analysis, or the whole project.

    The analysis is the one at the top of the git repository that holds FILE, an astra.yaml or
    a folder; a note says so where FILE is below the top. Each analysis it declares is
    validated with it. With no FILE, each astra.yaml under the current directory is found, and
    the analysis at the top of its repository is validated, once for each repository, and below
    the top of a repository whose top holds an astra.yaml, that analysis too, with the note on
    the current directory; a note names each one found that no declaration reaches, which isn't
    validated. Hidden, vendored
    and results directories are skipped. Analyses from another repository are fetched into the
    cache, once each; with --offline, nothing is fetched.

    Evidence verification (--verify-evidence) checks that quotes in prior_insights and
    findings, of each analysis in the working tree, actually exist in the source papers, as
    `astra paper verify-quote` checks one. Papers must be cached first using 'astra paper
    add'. Evidence that cites an output, or has no quote, is reported as skipped.

    A quote that isn't verified is an error of the report, as a broken rule is, at its place
    in astra.yaml: EVIDENCE_PAPER_MISSING where its paper isn't in the cache,
    EVIDENCE_PAPER_UNREADABLE where the paper can't be read, and EVIDENCE_QUOTE_NOT_FOUND
    where the quote isn't in the paper, or isn't on the page its location gives (`page=6`).

    With --json, the report is printed as JSON, as `astra.api.validate` gives it: its root,
    whether it is valid, and its diagnostics, and the notes go to stderr. For FILE it is the one
    report; with no FILE, a list of them, one for each repository. The exit code is unchanged:
    0 when every analysis is valid, 1 when one breaks a MUST or a quote isn't verified, and 2
    when one can't be validated, or the folder is in no repository and holds no astra.yaml.
    """
    from astra._internal.sources.reader import worktree
    from astra.errors import NoAnalysisError

    options = (verify_evidence and not skip_evidence, skip_evidence, as_json, offline)
    if file is not None:
        with environment():
            reader, asked = worktree(_folder(file))
        valid, document = _validate_one(reader, asked, (), *options)
        if as_json:
            write_json(document)
        if not valid:
            raise click.exceptions.Exit(FAILED)
        return
    here = Path.cwd()
    tops: dict[Path, tuple[Reader, list[str]]] = {}
    # Below the top of a repository whose top holds an astra.yaml, that analysis is validated
    # too, with the note on the current folder, as for FILE.
    noted: tuple[Path, str] | None = None
    with environment():
        try:
            reader, asked = worktree(here)
        except NoAnalysisError:
            pass
        else:
            if reader.repo is not None and asked and (reader.repo.top / "astra.yaml").is_file():
                tops[reader.repo.top] = (reader, [])
                noted = (reader.repo.top, asked)
        for folder in _found(here):
            reader, asked = worktree(folder)
            top = folder if reader.repo is None else reader.repo.top
            tops.setdefault(top, (reader, []))[1].append(asked)
    if not tops:
        with environment():
            worktree(here)  # in no repository, there is no analysis to judge: exit 2, as for FILE
        click.echo("Error: No astra.yaml found here.", err=as_json)
        raise click.exceptions.Exit(FAILED)
    failed: list[str] = []
    documents: list[dict[str, Any]] = []
    for index, (top, (reader, found)) in enumerate(tops.items()):
        if index and not as_json:
            click.echo()
        here_asked = noted[1] if noted is not None and noted[0] == top else None
        found = [folder for folder in found if folder != here_asked]
        valid, document = _validate_one(reader, here_asked, found, *options)
        documents.append(document)
        if not valid:
            failed.append(os.path.relpath(top / "astra.yaml", here))
    if as_json:
        write_json(documents)
    elif failed:
        click.echo()
        click.echo(f"{len(failed)}/{len(tops)} file(s) failed validation: {', '.join(failed)}")
    else:
        click.echo()
        click.echo(f"All {len(tops)} file(s) passed validation.")
    if failed:
        raise click.exceptions.Exit(FAILED)


def _folder(file: Path) -> Path:
    """The folder FILE names: FILE itself, or the folder of its astra.yaml."""
    if file.is_dir():
        return file
    if file.name == "astra.yaml":
        return file.parent
    raise click.BadParameter(
        f"{file} is neither an astra.yaml nor a folder: universes are in astra.yaml since "
        "ASTRA 0.1, so there is no universe file to validate",
        param_hint="FILE",
    )


def _validate_one(
    reader: Reader,
    asked: str | None,
    found: Sequence[str],
    verify_evidence: bool,
    skip_evidence: bool,
    as_json: bool,
    offline: bool,
) -> tuple[bool, dict[str, Any]]:
    """Validate the analysis at the top of the tree `reader` reads, and print its report unless
    `as_json`. With `verify_evidence`, the report holds the evidence's diagnostics too. The
    notes (`note`), on stderr beside JSON, come before the report for `asked`, the folder FILE
    names, and after it for each of the folders `found` holding an astra.yaml that no
    declaration reaches, each a path from that top; none where the top can't be read, as what
    it declares isn't known. Gives whether it is valid, and the report as JSON."""
    from astra._internal.analysis.stack import Identity
    from astra._internal.analysis.validate import validated
    from astra._internal.sources.remote import Remotes

    with environment():
        report, context = validated(reader, Remotes(offline=offline))
    judged = None if context is None else context.stack
    unreached = [] if judged is None else [f for f in found if Identity(f) not in judged.analyses]
    said = None if asked is None else note(reader, asked, judged)
    if said is not None:
        click.echo(said, err=as_json)
    stack = judged if report.valid and not skip_evidence else None
    summary: list[str] = []
    if stack is not None and verify_evidence:
        with environment():
            failed, summary = _verify(stack)
        # Each is an error, so a quote that isn't verified leaves the report invalid.
        report = replace(
            report,
            valid=report.valid and not failed,
            diagnostics=(*report.diagnostics, *failed),
        )
    if not as_json:
        from astra.cli.text.validate import show

        show(report)
        for line in summary:
            click.echo(line)
        if stack is not None and not verify_evidence:
            _suggest(stack)
    for folder in unreached:
        said = note(reader, folder, judged)
        if said is not None:
            click.echo(said, err=as_json)
    return report.valid, report.to_json()


def _insights(stack: Stack) -> Iterator[tuple[str, Identity, str, Insight]]:
    """The prior insights and findings of each analysis of `stack` in the working tree, each
    with its field, its analysis and its id."""
    for member, analysis in stack.determined():
        if member.identity.commit is not None:
            continue
        found = {"prior_insights": analysis.prior_insights, "findings": analysis.findings}
        for label, insights in found.items():
            for insight_id, insight in insights.items():
                yield label, member.identity, insight_id, insight


def _suggest(stack: Stack) -> None:
    """Where the analyses have evidence, say how to verify its quotes."""
    counts = {"prior_insights": [0, 0], "findings": [0, 0]}
    for label, _, _, insight in _insights(stack):
        counts[label][0] += 1
        counts[label][1] += len(insight.evidence)
    (prior, prior_evidence), (findings, finding_evidence) = counts.values()
    if prior_evidence + finding_evidence:
        click.echo(
            f"\nNote: {prior} prior insight(s) ({prior_evidence} evidence) and "
            f"{findings} finding(s) ({finding_evidence} evidence) found."
        )
        click.echo("Run with --verify-evidence to verify quotes exist in papers.")


def _verify(stack: Stack) -> tuple[list[Diagnostic], list[str]]:
    """Seek the quotes of the evidence of each analysis in the working tree in the cached
    papers, as `astra.api.verify_quote` does. Gives an error for each that isn't found, at its
    place in its analysis's file, as a validation error is given: `EVIDENCE_PAPER_MISSING` at
    the `doi` of one whose paper isn't in the cache, `EVIDENCE_PAPER_UNREADABLE` where the
    paper's text can't be read, and `EVIDENCE_QUOTE_NOT_FOUND` at a `quote` that isn't in its
    paper, or isn't on the page its `location` gives. And gives the lines that sum up what was
    verified and skipped: evidence that cites an output has no paper, and evidence with no quote
    nothing to seek."""
    from astra import api
    from astra._internal.papers import library
    from astra.model.diagnostic import Diagnostic

    found: list[Diagnostic] = []
    summary: list[str] = []
    for label in ("prior_insights", "findings"):
        insights = [
            (at, id_, insight) for field, at, id_, insight in _insights(stack) if field == label
        ]
        if not insights:
            continue
        verified = artifacts = unquoted = failed = 0
        for identity, insight_id, insight in insights:
            for index, item in enumerate(insight.evidence):
                if item.doi is None:
                    artifacts += 1
                    continue
                if item.quote is None:
                    unquoted += 1
                    continue
                named = item.doi + ("" if item.version is None else f" version {item.version}")
                code, field = "EVIDENCE_QUOTE_NOT_FOUND", "quote"
                try:
                    status = api.verify_quote(
                        item.doi, item.quote, version=item.version, location=item.location
                    )
                except api.PaperError as error:
                    code, field, message = "EVIDENCE_PAPER_UNREADABLE", "doi", str(error)
                else:
                    if status.state == "found":
                        verified += 1
                        continue
                    if status.state == "no_paper":
                        add = f"astra paper add {item.doi}"
                        add += "" if item.version is None else f" --version {item.version}"
                        code, field = "EVIDENCE_PAPER_MISSING", "doi"
                        message = (
                            f"the paper of {named} isn't in the cache, so its quote isn't "
                            f"verified: run `{add}`"
                        )
                    elif status.state == "elsewhere":
                        message = (
                            f"the quote isn't found in the paper of {named} on page "
                            f"{library.page(item.location)}, where its location places it "
                            f"(it is on page {status.page})"
                        )
                    else:
                        message = (
                            f"the quote isn't found in the paper of {named}: copy it exactly "
                            "from the paper, and check the DOI and version"
                        )
                failed += 1
                at = stack.location(identity, (label, insight_id, "evidence", index, field))
                found.append(Diagnostic(code, "error", message, at))
        parts = [f"{verified}/{verified + artifacts + unquoted + failed} verified"]
        if artifacts:
            parts.append(f"{artifacts} SKIPPED (artifact)")
        if unquoted:
            parts.append(f"{unquoted} skipped")
        if failed:
            parts.append(f"{failed} failed")
        summary.append(f"Evidence ({label}): " + ", ".join(parts))
    found.sort(key=lambda d: (d.location.file, d.location.line or 0, d.location.column or 0))
    return found, summary


def _found(here: Path) -> list[Path]:
    """The folder of each astra.yaml under `here`, a folder before those below it."""
    found: list[Path] = []
    for folder, children, files in os.walk(here):
        children[:] = sorted(c for c in children if not c.startswith(".") and c not in SKIPPED)
        if "astra.yaml" in files:
            found.append(Path(folder).resolve())
    return found
