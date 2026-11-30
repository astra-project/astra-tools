"""The public surface of astra-tools: everything a tool built on it imports, from here.

Three questions of an analysis, each a function of the files and git, none of which runs a
recipe, and each answered in plain data that writes as JSON (`astra.model`):

- `validate`: is it valid (`ValidationReport`);
- `resolve`: what does it mean, with every rule of the specification already applied
  (`ResolvedAnalysis`): its analyses and what they declare, each universe's selection, and the
  results in scope, each with where it is kept, what it reads and its command as it runs;
- `status`: how do its results stand (`StatusReport`): for each result of the resolved
  analysis, whether its record still holds. It is what the specification's checker answers.

An analysis is a repository's: the `astra.yaml` at its top, which has the universes, and those
of the folders below it, each a part of it whether or not anything refers to it. Each function
takes the folder of one of them, and reads every analysis of its repository.

What a tool writes: `init_analysis`, an empty analysis where a folder has none, and
`write_record`, a result's record at its place.

And, apart from any analysis, the papers that evidence cites: `paper` looks one up in the paper
cache, `add_paper` puts one there and `verify_quote` seeks a quote in one. These aren't
functions of the files and git: the cache is this machine's, `add_paper` uses the network, and
matching a quote is astra-tools' own, as the specification has no rule on it.

What to build, in what order, where and in which environment is a runner's own business, and
nothing here says it: the results `resolve` gives are those a check covers, and a runner
chooses among them.
"""

from __future__ import annotations

import os
from pathlib import Path

from astra._internal.analysis.resolve import read as _read
from astra._internal.analysis.validate import validate as _validate
from astra._internal.documents import scaffold as _scaffold
from astra._internal.papers import library as _library
from astra._internal.results.records import write_record
from astra._internal.results.status import status as _status
from astra._internal.sources import paths as _paths
from astra._internal.sources.reader import worktree as _worktree
from astra._internal.sources.remote import Remotes as _Remotes
from astra.errors import (
    CacheError,
    GitError,
    InvalidAnalysisError,
    NoAnalysisError,
    PaperError,
)
from astra.model.diagnostic import Diagnostic, Location
from astra.model.paper import Paper, QuoteStatus
from astra.model.provenance_record import (
    Environment,
    Generation,
    ProvenanceRecord,
    RecordedInput,
    Runner,
)
from astra.model.resolved_analysis import (
    Analysis,
    AuthoredReference,
    Commit,
    Decision,
    Evidence,
    EvidenceBinding,
    FragmentSelector,
    Input,
    Insight,
    Option,
    Output,
    ResolvedAnalysis,
    Resources,
    Result,
    Source,
    Switch,
    TextQuoteSelector,
    Universe,
)
from astra.model.status_report import Bytes, EvidenceStatus, Status, StatusReport
from astra.model.validation_report import ValidationReport

__all__ = [
    "Analysis",
    "AuthoredReference",
    "EvidenceBinding",
    "Switch",
    "Bytes",
    "CacheError",
    "Commit",
    "Decision",
    "Diagnostic",
    "Environment",
    "Evidence",
    "EvidenceStatus",
    "FragmentSelector",
    "Generation",
    "GitError",
    "Input",
    "Insight",
    "InvalidAnalysisError",
    "Location",
    "NoAnalysisError",
    "Option",
    "Output",
    "Paper",
    "PaperError",
    "ProvenanceRecord",
    "QuoteStatus",
    "RecordedInput",
    "ResolvedAnalysis",
    "Resources",
    "Result",
    "Runner",
    "Source",
    "Status",
    "StatusReport",
    "TextQuoteSelector",
    "Universe",
    "ValidationReport",
    "add_paper",
    "init_analysis",
    "paper",
    "resolve",
    "status",
    "validate",
    "verify_quote",
    "write_record",
]


def validate(
    path: str | os.PathLike[str] | None = None, *, offline: bool = False
) -> ValidationReport:
    """The validator's report on the analysis whose folder is `path`, the current folder by
    default. Nothing is searched for: the folder holds the analysis's `astra.yaml`.

    It is read in the working tree of the git repository that holds it, with every analysis of
    that repository: the one at its top, whose universes select the decisions, and each one
    folder names can address from there. A submodule is read at the commit its gitlink has in
    HEAD, whatever its checkout holds. A commit is got from a remote into the cache, once;
    `offline`, nothing is fetched, and only the commits kept from earlier fetches can be got.
    Raises NoAnalysisError where there is no analysis, GitError where git can't be run,
    CacheError where the cache can't be used, and OSError where a file can't be read.
    """
    return _validate(*_worktree(path), _Remotes(offline=offline))


def resolve(
    path: str | os.PathLike[str] | None = None,
    *,
    offline: bool = False,
    commits: str | None = None,
) -> ResolvedAnalysis:
    """The analysis whose folder is `path`, read as `validate` reads it, resolved
    (`astra.model.resolved_analysis`), with `head`, the commit its repository is on. Its
    results are those in scope, which start at every analysis of the repository, whichever
    folder `path` is; each path is from that folder.

    `commits` is for a runner that gives a recipe files from another commit: a folder, from the
    analysis's folder, under which it puts each such file at `<commits>/<commit id>/<its path
    in that commit's tree>`. Given it, a result that reads a file at a commit, an input's or a
    result from a commit's bytes, has a command, in which its placeholder gives that path.

    Raises InvalidAnalysisError where the analysis breaks a `MUST`, ValueError where `commits`
    isn't a relative path that stays inside the analysis's folder, and otherwise as `validate`
    does."""
    if commits is not None and (commits.startswith("/") or _paths.join("", commits) in (None, "")):
        raise ValueError(
            f"commits is {commits!r}: give a folder inside the analysis's, as a relative path"
        )
    return _read(path, _Remotes(offline=offline), commits=commits).analysis


def status(path: str | os.PathLike[str] | None = None, *, offline: bool = False) -> StatusReport:
    """How the results of the analysis whose folder is `path` stand, read as `validate` reads
    it, with the records and bytes that are in the working tree: the status of each result
    `resolve` gives, by the result's id and by the specification's check rules, and its
    evidence's (`astra.model.status_report`).

    The report holds none of the analysis itself: `resolve` gives that. Both give `head`, the
    commit the repository was on, so a runner that asks for each can tell that nothing was
    committed between the two. Raises InvalidAnalysisError where the analysis breaks a `MUST`,
    and otherwise as `validate` does."""
    remotes = _Remotes(offline=offline)
    return _status(_read(path, remotes), remotes)


def init_analysis(directory: str | os.PathLike[str]) -> None:
    """Converge `directory` into an analysis: where it has no `astra.yaml`, write one with a
    `spec_version` and a label and nothing declared, the folder made if need be.

    Idempotent: an `astra.yaml` already there is left exactly as it is, so a second call changes
    nothing, and a folder that holds an analysis is safe to pass. Nothing else is written or
    looked at, so a tool scaffolds into a folder under its own conventions; `astra init` adds a
    `.gitignore` and a git repository. Raises OSError where the file can't be written."""
    _scaffold.init_analysis(Path(directory))


def paper(doi: str, *, version: int | None = None) -> Paper | None:
    """The paper of `doi` in the paper cache, at `version` where evidence gives one; None where
    it isn't there. Raises CacheError where the cache can't be used."""
    return _library.paper(doi, version)


def add_paper(
    doi: str, *, version: int | None = None, pdf: str | os.PathLike[str] | None = None
) -> Paper:
    """Put the paper of `doi` in the paper cache, and give it: the PDF at `pdf`, or, with none,
    the one arXiv has for an arXiv DOI (`10.48550/arXiv.<id>`), at `version` where one is
    given. No other paper is downloaded. One already in the cache is given as it is. Raises
    PaperError where no PDF can be got or the file isn't a PDF, CacheError where the cache
    can't be used, and OSError where `pdf` can't be read."""
    return _library.add_paper(doi, version, pdf)


def verify_quote(
    doi: str,
    quote: TextQuoteSelector,
    *,
    version: int | None = None,
    location: FragmentSelector | None = None,
) -> QuoteStatus:
    """Whether `quote` is in the cached paper of `doi`, the fields being an `Evidence`'s own:
    `found`, with the page it is on; `elsewhere` where `location` gives a page of a PDF and the
    quote is on another; `not_found`; and `no_paper` where the paper isn't in the cache. The
    match allows for what extracting a PDF's text changes. Raises PaperError where the PDF's
    text can't be read, and CacheError where the cache can't be used."""
    return _library.verify_quote(doi, quote, version, location)
