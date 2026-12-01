"""validate(): the validator's report on an analysis, the one at the top of the tree read.

It binds the stack (`stack`): every `astra.yaml` of it, by the parse and schema rules and
astra-tools' `UNSUPPORTED_SPEC_VERSION`. Then it runs the validator rules (`rules`) on the
stack, or reports `NOT_IN_REPOSITORY` for a root in no repository, whose declarations aren't
followed. Inside a repository, the root is the analysis at its top: where the top holds no
`astra.yaml` file, which a symlink or a folder isn't, there is nothing to bind, and the report
is `MISSING_TOP_ANALYSIS` alone. The validator codes no check of this build reports are listed
in the report as `unchecked`.
"""

from __future__ import annotations

from astra._internal.analysis import rules
from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import bind
from astra._internal.documents import contract, load
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.reader import Reader
from astra._internal.sources.remote import Remotes
from astra.model.diagnostic import Diagnostic, Location
from astra.model.validation_report import ValidationReport

CODES = frozenset({"NOT_IN_REPOSITORY", "MISSING_TOP_ANALYSIS"})
"""The validator codes checked here, beside those `load`, `contract` and the rules report."""

FILE = "astra.yaml"
"""The root's file: the one at the top."""


def _order(location: Location) -> tuple[bool, str, str, int, int]:
    """The working tree's files first, then each commit's, each file in order of place."""
    commit = location.commit
    file, line, column = location.file, location.line or 0, location.column or 0
    return commit is not None, commit or "", file, line, column


def _top(reader: Reader, catalogue: Catalogue) -> list[Diagnostic]:
    """`MISSING_TOP_ANALYSIS`, at `astra.yaml`, where the top of the repository `reader` reads
    holds no `astra.yaml` file."""
    entry = reader.stat(FILE)
    if entry is not None and entry.kind == "file":
        return []
    message = (
        "the top of this repository holds no astra.yaml file (a symlink or a folder isn't one), "
        "and the analysis is the one there: put one there; one with only a `spec_version` will do"
    )
    location = Location(FILE, "", None, None)
    return [catalogue.diagnostic("MISSING_TOP_ANALYSIS", message, location)]


def unchecked(catalogue: Catalogue) -> tuple[str, ...]:
    """The validator codes of the catalogue that no check of this build reports."""
    checked = load.CODES | contract.CODES | CODES | rules.CODES
    return tuple(code for code in catalogue.codes("validator") if code not in checked)


def validate(reader: Reader, remotes: Remotes | None = None) -> ValidationReport:
    """The report on the analysis at the top of the tree `reader` reads, whose `astra.yaml` is
    there; commits are got from remotes through `remotes`. Raises OSError if a file of the stack
    can't be read."""
    return validated(reader, remotes)[0]


def validated(
    reader: Reader, remotes: Remotes | None = None
) -> tuple[ValidationReport, Context | None]:
    """The report, as `validate` gives it, and the stack it judged, with what the rules worked
    out of it: None where the top holds no `astra.yaml` file, its file isn't a valid document,
    or it is in no repository. A valid report always has its stack."""
    catalogue = Catalogue.load()
    context = None
    found = _top(reader, catalogue) if reader.repo is not None else []
    if not found:
        stack, diagnostics = bind(reader, "", catalogue, remotes)
        found.extend(diagnostics)
        if reader.repo is None:
            # NOT_IN_REPOSITORY is about the folder, not the file, so it is reported beside the
            # parse and schema rules and UNSUPPORTED_SPEC_VERSION.
            message = (
                "the analysis's folder isn't in the working tree of a git repository: "
                "make one with `git init`, or move the analysis into one"
            )
            location = Location(FILE, "", None, None)
            found.append(catalogue.diagnostic("NOT_IN_REPOSITORY", message, location))
        elif stack is not None:
            context = Context(stack, catalogue)
            found.extend(rules.check(context))
    ordered = sorted(found, key=lambda d: _order(d.location) + (d.code,))
    valid = all(diagnostic.level != "error" for diagnostic in ordered)
    return ValidationReport(FILE, valid, tuple(ordered), unchecked(catalogue)), context
