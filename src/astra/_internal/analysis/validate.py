"""validate(): the validator's report on an analysis.

The analysis is the `astra.yaml` at the top of a git repository's working tree, validated with
its sub-analyses and every analysis it declares at a commit: its stack. Binding reads every
`astra.yaml` of it (`stack`), by the parse and schema rules and astra-tools'
`UNSUPPORTED_SPEC_VERSION`; then the validator rules run on the stack (`rules`). The two rules
about the analysis's repository are checked here: `NOT_IN_REPOSITORY`, reported beside the parse
and schema rules of an analysis in no repository, whose declarations aren't followed; and
`MISSING_TOP_ANALYSIS`, that the top of the repository holds an `astra.yaml` file, which a
symlink or a folder isn't, where nothing else can be read. The validator codes no check of this
build reports are listed in the report as `unchecked`.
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
"""The analysis's file, at the top of the tree read."""


def _order(location: Location) -> tuple[bool, str, str, int, int]:
    """The working tree's files first, then each commit's, each file in order of place."""
    commit = location.commit
    file, line, column = location.file, location.line or 0, location.column or 0
    return commit is not None, commit or "", file, line, column


def unchecked(catalogue: Catalogue) -> tuple[str, ...]:
    """The validator codes of the catalogue that no check of this build reports."""
    checked = load.CODES | contract.CODES | CODES | rules.CODES
    return tuple(code for code in catalogue.codes("validator") if code not in checked)


def validate(reader: Reader, remotes: Remotes | None = None) -> ValidationReport:
    """The report on the analysis at the top of the working tree `reader` reads; commits are got
    from remotes through `remotes`. Raises OSError if a file of the stack can't be read."""
    return validated(reader, remotes)[0]


def validated(
    reader: Reader, remotes: Remotes | None = None
) -> tuple[ValidationReport, Context | None]:
    """The report, as `validate` gives it, and the stack it judged, with what the rules worked
    out of it: None where the analysis's file isn't a valid document, or it is in no
    repository. A valid report always has its stack."""
    catalogue = Catalogue.load()
    found: list[Diagnostic] = []
    context = None
    entry = reader.stat(FILE)
    if reader.repo is not None and (entry is None or entry.kind != "file"):
        message = (
            "the top of this repository holds no astra.yaml file (a symlink or a folder isn't "
            "one): an analysis is the astra.yaml at the top of its repository, so put one there; "
            "one with only a `spec_version` will do"
        )
        location = Location(FILE, "", None, None)
        found.append(catalogue.diagnostic("MISSING_TOP_ANALYSIS", message, location))
    else:
        stack, diagnostics = bind(reader, catalogue, remotes)
        found.extend(diagnostics)
        if reader.repo is None:
            # NOT_IN_REPOSITORY is about the folder, not the file, so it is reported beside the
            # parse and schema rules and UNSUPPORTED_SPEC_VERSION.
            message = (
                "the analysis's folder isn't in the working tree of a git repository: "
                "make one with `git init`, or move the analysis into one"
            )
            found.append(
                catalogue.diagnostic("NOT_IN_REPOSITORY", message, Location(FILE, "", None, None))
            )
        elif stack is not None:
            context = Context(stack, catalogue)
            found.extend(rules.check(context))
    unique = dict.fromkeys(found)
    ordered = sorted(unique, key=lambda d: _order(d.location) + (d.code,))
    valid = all(diagnostic.level != "error" for diagnostic in ordered)
    return ValidationReport(FILE, valid, tuple(ordered), unchecked(catalogue)), context
