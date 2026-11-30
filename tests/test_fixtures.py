"""astra-spec's documents (`tests/data/`): each invalid one gives exactly
the code and pointer its header names, and the `# also:` one where it has one; each valid one
gives nothing. An `astra.yaml` is validated in a git repository, and a record checked by the
contract.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from astra import api
from astra._internal.documents.catalogue import Catalogue
from astra._internal.documents.contract import Contract
from astra._internal.documents.load import ParseError, load_json
from tests.conftest import git_init
from tests.spec import DOCUMENTS


def fixtures(kind: str) -> list[Path]:
    """The documents of `kind`, `valid` or `invalid`."""
    folder = DOCUMENTS / kind
    return sorted([*folder.glob("*.yaml"), *folder.glob("*.json")])


def expected(path: Path) -> set[tuple[str, str]]:
    """`(pointer, code)` from the header: `# rule:`, `# fails at:` and `# also:` lines, in the
    fixture, or for a record in its `.header` sidecar. A parse error is at the whole file."""
    header = path.with_suffix(".header") if path.suffix == ".json" else path
    lines = header.read_bytes().decode("ascii", "replace").split("\n")[:3]
    rule = re.fullmatch(r"# rule: (\S+)", lines[0])
    fails_at = re.fullmatch(r"# fails at: (\S+)", lines[1])
    assert rule and fails_at, f"{path.name} has no header"
    pairs = {(fails_at[1], rule[1])}
    also = re.fullmatch(r"# also: (\S+) at (\S+)", lines[2].rstrip("\r"))
    if also:
        pairs.add((also[2], also[1]))
    return {("" if at in ("(root)", "parse") else at, code) for at, code in pairs}


def test_the_fixtures_are_found() -> None:
    assert len(fixtures("valid")) >= 10
    assert len(fixtures("invalid")) >= 100


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> api.ValidationReport:
    """The validator's report on a git repository holding each `astra.yaml` fixture as the
    analysis of a folder of its own, named after it, below a root that declares nothing: every
    analysis of a repository is read with its root, so one report holds each fixture's
    diagnostics, in its own file. Nothing is fetched for the remotes some fixtures declare."""
    top = git_init(tmp_path_factory.mktemp("fixtures"))
    (top / "astra.yaml").write_text('spec_version: "0.1.0"\n', encoding="utf-8")
    for path in [*fixtures("valid"), *fixtures("invalid")]:
        if path.suffix == ".yaml":
            (top / path.stem).mkdir()
            (top / path.stem / "astra.yaml").write_bytes(path.read_bytes())
    return api.validate(top, offline=True)


@pytest.fixture(scope="module")
def contract() -> Contract:
    return Contract.load(Catalogue.load())


def found(path: Path, report: api.ValidationReport, contract: Contract) -> set[tuple[str, str]]:
    """The parse and schema diagnostics, and UNSUPPORTED_SPEC_VERSION, that the fixture gives,
    in its own file: those that decide whether a document is valid. A fixture is one document,
    and the validator rules it breaks, such as a declaration of a folder that isn't there, are
    no part of its point."""
    if path.suffix == ".yaml":
        layers = {"parse", "schema"}
        return {
            (d.location.pointer, d.code)
            for d in report.diagnostics
            if d.location.file == f"{path.stem}/astra.yaml"
            and (
                contract.catalogue.rule(d.code).layer in layers
                or d.code == "UNSUPPORTED_SPEC_VERSION"
            )
        }
    try:
        document = load_json(path.read_bytes())
    except ParseError as error:
        return {("", error.code)}
    return {(d.location.pointer, d.code) for d in contract.check_record(document, path.name)}


@pytest.mark.parametrize("path", fixtures("valid"), ids=lambda path: path.stem)
def test_a_valid_fixture_gives_nothing(
    path: Path, report: api.ValidationReport, contract: Contract
) -> None:
    assert found(path, report, contract) == set()


@pytest.mark.parametrize("path", fixtures("invalid"), ids=lambda path: path.stem)
def test_an_invalid_fixture_gives_its_header(
    path: Path, report: api.ValidationReport, contract: Contract
) -> None:
    assert found(path, report, contract) == expected(path)
