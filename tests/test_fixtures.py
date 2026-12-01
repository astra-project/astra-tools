"""astra-spec's documents (`tests/data/`): each invalid one gives exactly
the code and pointer its header names, and the `# also:` one where it has one; each valid one
gives nothing. An `astra.yaml` is validated offline, through the API, as the top `astra.yaml`
of a git repository of its own, and a record checked by the contract.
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
def contract() -> Contract:
    return Contract.load(Catalogue.load())


def found(path: Path, top: Path, contract: Contract) -> set[tuple[str, str]]:
    """The parse and schema diagnostics, and UNSUPPORTED_SPEC_VERSION, that the fixture gives:
    those that decide whether a document is valid. An `astra.yaml` is the top one of a new git
    repository at `top`. A fixture is one document, and the validator rules it breaks, such as
    a declaration of a folder that isn't there, are no part of its point."""
    if path.suffix == ".yaml":
        (git_init(top) / "astra.yaml").write_bytes(path.read_bytes())
        report = api.validate(top, offline=True)
        layers = {"parse", "schema"}
        return {
            (d.location.pointer, d.code)
            for d in report.diagnostics
            if contract.catalogue.rule(d.code).layer in layers
            or d.code == "UNSUPPORTED_SPEC_VERSION"
        }
    try:
        document = load_json(path.read_bytes())
    except ParseError as error:
        return {("", error.code)}
    return {(d.location.pointer, d.code) for d in contract.check_record(document, path.name)}


@pytest.mark.parametrize("path", fixtures("valid"), ids=lambda path: path.stem)
def test_a_valid_fixture_gives_nothing(path: Path, tmp_path: Path, contract: Contract) -> None:
    assert found(path, tmp_path, contract) == set()


@pytest.mark.parametrize("path", fixtures("invalid"), ids=lambda path: path.stem)
def test_an_invalid_fixture_gives_its_header(
    path: Path, tmp_path: Path, contract: Contract
) -> None:
    assert found(path, tmp_path, contract) == expected(path)
