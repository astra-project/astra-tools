"""The status report: how each result of an analysis stands, its evidence, and where the
bytes of its results and inputs are.

It holds a status for each result of the resolved analysis, by the result's id, and no more of
the analysis than that: `resolve` gives the analysis. `head` is on both, so a reader that asked
for each can tell the two were read at the same commit.

A result's state never depends on its own bytes: one that isn't fetched reads as it would
fetched, with its bytes `absent`. It does depend on its inputs' content, which a stand-in tells
without the content where it gives its SHA-256, as a Git LFS pointer and a git-annex key of a
SHA-256 backend do: such an input needs no fetching either. Not every git-annex link gives one:
an input with a key of another backend, such as DataLad's default MD5E, must be fetched for the
results made from it to be compared. `Bytes` says where the bytes of each result and each input
are, and which tool keeps them, for a runner to fetch them as it sees fit.

A result is `unchanged` where it has a record at its place and nothing it is made from has
changed since the commit the record names; `stale` where something has; and `missing` where its
place has no record that is the result's own. Separately, its bytes are `present` where those at
its place hash to its record's, and `absent` otherwise.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from astra.model import to_json
from astra.model.diagnostic import Diagnostic
from astra.model.provenance_record import ProvenanceRecord

State = Literal["unchanged", "stale", "missing"]


@dataclass(frozen=True)
class Bytes:
    """Whether the content of a file an analysis names, an input's or a result's, is in this
    clone."""

    state: Literal["present", "absent"]  # present where reading the file's path gives the
    # content, through a stand-in's link too; for a result, the content its record gives
    kept_by: str | None = None  # the tool whose stand-in is at the path: `git-annex` or
    # `Git LFS`. With `absent`, the content needs fetching, with that tool


@dataclass(frozen=True)
class Status:
    """A result's status."""

    state: State
    bytes: Bytes | None = None  # where its bytes are; None for a result of an analysis from a
    # commit that no recipe reads
    record: ProvenanceRecord | None = None  # its record, where its place holds one that is the
    # result's
    why: tuple[Diagnostic, ...] = ()  # each rule the result itself breaks
    stale_inputs: tuple[str, ...] = ()  # each entry of its output's `inputs` that reads a result
    # that isn't unchanged, or one made again since with other bytes than the record gives


@dataclass(frozen=True)
class EvidenceStatus:
    """An item of the working tree's evidence that cites an output, and the status it gets: the
    worst of the results it cites, and `missing` where it cites none."""

    insight: str  # the insight it backs, by ref
    index: int  # which item of the insight's `evidence`, from zero
    state: State
    why: tuple[Diagnostic, ...] = ()  # STALE_EVIDENCE, where it isn't unchanged


@dataclass(frozen=True)
class StatusReport:
    """How an analysis's results stand: each result's status, by the result's id, and the status
    of each evidence that cites one."""

    head: str | None  # the commit the repository was on when it was read, as
    # `ResolvedAnalysis.head` gives it
    statuses: Mapping[str, Status]
    evidence: tuple[EvidenceStatus, ...]
    inputs: Mapping[str, Bytes]  # where each input's content is, by the input's ref
    schema_version: Literal["astra-tools.status-report.v1"] = field(
        default="astra-tools.status-report.v1", init=False
    )

    def to_json(self) -> dict[str, Any]:
        """The report as JSON (`astra.model.to_json`)."""
        value: dict[str, Any] = to_json(self)
        return value
