"""Every validator code of rules.json, and of astra-tools' own, has a case that makes the
validator report it, at the pointer the case gives, and `unchecked` is empty. astra-spec's
examples and the worked example are in `test_validate.py`.

The cases are small stacks, each the analysis at the top of a repository of its own. The modules
beside this one (`test_names.py`, `test_inputs.py`, ...) hold each rule's breaking and keeping
cases in full, and the cases where a rule isn't checked.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis import validate
from astra._internal.documents.catalogue import Catalogue
from tests.conftest import MINIMAL, git, head, repository

OUTPUT = """\
outputs:
  result:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
"""
"""One output, `result`."""

READING = OUTPUT.replace("    recipe:", "    inputs: [input1]\n    recipe:")
"""`result`, reading `input1`."""

DECISIONS = """\
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
"""
"""A decision, `decision1`, and an output with results per universe made with it."""

SUBANALYSIS = """spec_version: "0.1.0"\n""" + DECISIONS
"""A sub-analysis with a decision of its own, for the analysis to declare."""

ZERO = "0" * 40
"""A full commit id that no repository has."""


@dataclass(frozen=True)
class Case:
    """A stack that breaks a code: its analysis's `astra.yaml` after `spec_version`, the other
    files committed beside it, and the pointer, in the file where it is reported, of the code."""

    root: str
    pointer: str
    files: Mapping[str, str] = field(default_factory=dict)


CASES: Mapping[str, Case] = {
    "NOT_IN_REPOSITORY": Case(OUTPUT, ""),
    "MISSING_TOP_ANALYSIS": Case(OUTPUT, ""),
    "UNSUPPORTED_SPEC_VERSION": Case(OUTPUT, "/spec_version"),
    "UNRESOLVED_ADDRESS": Case(
        OUTPUT.replace("    recipe:", "    inputs: [nothing]\n    recipe:"),
        "/outputs/result/inputs/0",
    ),
    "MISSING_INPUT_FILE": Case(
        "inputs: {input1: {path: data/input1.csv}}\n" + READING, "/inputs/input1/path"
    ),
    "INPUT_NOT_TRACKED": Case(
        "inputs: {input1: {path: data/input1.csv}}\n" + READING, "/inputs/input1/path"
    ),
    "MISPLACED_INPUT": Case(
        "analyses: {subanalysis: {path: subanalysis}}\n"
        "inputs: {input1: {path: subanalysis/data.csv}}\n" + READING,
        "/inputs/input1/path",
        {"subanalysis/astra.yaml": MINIMAL, "subanalysis/data.csv": "1\n"},
    ),
    "RESERVED_PATH": Case(
        "analyses: {old: {path: results/old}}\n" + OUTPUT,
        "/analyses/old/path",
        {"results/old/astra.yaml": MINIMAL},
    ),
    "UNKNOWN_OPTION": Case(
        DECISIONS + "universes: {u1: {decisions: {decision1: c}}}\n",
        "/universes/u1/decisions/decision1",
    ),
    "AMBIGUOUS_ID": Case(
        "inputs: {result: {path: data.csv}}\n" + OUTPUT, "/outputs", {"data.csv": "1\n"}
    ),
    "OUTPUT_CYCLE": Case(
        """\
outputs:
  output1:
    type: metric
    format: json
    inputs: [output2]
    recipe:
      command: python make.py '{output}'
  output2:
    type: metric
    format: json
    inputs: [output1]
    recipe:
      command: python make.py '{output}'
""",
        "/outputs/output1/inputs/0",
    ),
    "UNDECLARED_TEMPLATE_REF": Case(
        OUTPUT.replace("'{output}'", "'{inputs.input2}' '{output}'"),
        "/outputs/result/recipe/command",
    ),
    "UNIVERSES_IN_SUB_ANALYSIS": Case(
        "analyses: {subanalysis: {path: subanalysis}}\n" + OUTPUT,
        "/universes",
        {"subanalysis/astra.yaml": SUBANALYSIS + "universes: {v1: {decisions: {decision1: a}}}\n"},
    ),
    "UNKNOWN_DERIVED_FROM": Case(
        DECISIONS + "universes:\n  u1: {decisions: {decision1: a}}\n  u2: {derived_from: u9}\n",
        "/universes/u2/derived_from",
    ),
    "DERIVED_FROM_CYCLE": Case(
        DECISIONS + "universes:\n  u1: {derived_from: u2}\n  u2: {derived_from: u1}\n",
        "/universes/u1/derived_from",
    ),
    "EXCLUDED_OPTION_SELECTED": Case(
        """\
decisions:
  decision2:
    options: {a: {}, b: {}, c: {excluded: It needs data this analysis doesn't have.}}
universes:
  u1: {decisions: {decision2: c}}
"""
        + OUTPUT.replace("    recipe:", "    decisions: [decision2]\n    recipe:"),
        "/universes/u1/decisions",
    ),
    "INVALID_INSIGHT_REF": Case(
        "decisions:\n  decision1:\n    options: {a: {insights: [insight2]}, b: {}}\n" + OUTPUT,
        "/decisions/decision1/options/a/insights/0",
    ),
    "DECLARATION_OUTSIDE_REPOSITORY": Case(
        "analyses: {up: {path: ..}}\n" + OUTPUT, "/analyses/up/path"
    ),
    "MISSING_DECLARED_ANALYSIS": Case(
        "analyses: {subanalysis: {path: subanalysis}}\n" + OUTPUT,
        "/analyses/subanalysis/path",
    ),
    "DUPLICATE_ELEMENT": Case(
        "analyses: {subanalysis: {path: subanalysis}, again: {path: subanalysis}}\n"
        + OUTPUT.replace("    recipe:", "    decisions: [subanalysis.decision1]\n    recipe:")
        + "universes: {u1: {decisions: {subanalysis.decision1: a, again.decision1: a}}}\n",
        "/universes/u1/decisions",
        {"subanalysis/astra.yaml": SUBANALYSIS},
    ),
    "MISSING_DECISION": Case(
        DECISIONS.replace("outputs:", "  decision2:\n    options: {a: {}, b: {}}\noutputs:")
        + "universes: {u1: {decisions: {decision1: a}}}\n",
        "/universes/u1/decisions",
    ),
    "UNKNOWN_PIN_UNIVERSE": Case(
        DECISIONS
        + """\
  output2:
    type: table
    format: csv
    inputs: [output1#u9]
    recipe:
      command: python make.py '{output}'
universes: {u1: {decisions: {decision1: a}}}
""",
        "/outputs/output2/inputs/0",
    ),
    "PIN_NOT_IDENTIFIED": Case(
        DECISIONS
        + """\
  output2:
    type: table
    format: csv
    inputs: [gate#u1]
    recipe:
      command: python make.py '{inputs.gate#u1}' '{output}'
switches:
  gate:
    decision: decision1
    cases: {b: output1}
universes: {u1: {decisions: {decision1: a}}}
""",
        "/outputs/output2/inputs/0",
    ),
    "COMMIT_NOT_FOUND": Case(
        f"analyses: {{old: {{path: ., commit: '{ZERO}'}}}}\n" + OUTPUT,
        "/analyses/old/commit",
    ),
    "COMMIT_NOT_ANCESTOR": Case(
        "analyses: {side: {path: ., commit: '{side}'}}\n" + OUTPUT,
        "/analyses/side/commit",
    ),
    "REMOTE_UNREACHABLE": Case(
        f"analyses: {{up: {{url: 'file:///nowhere/up.git', commit: '{ZERO}'}}}}\n" + OUTPUT,
        "/analyses/up",
    ),
}
"""For each validator code, a case that breaks it, at a pointer of the file it is reported in."""


def text(root: str) -> str:
    return 'spec_version: "0.1.0"\n' + root


@pytest.fixture(scope="module")
def cases(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with a repository per case, each named by its code in lower case, its analysis
    at its top:

    - `UNSUPPORTED_SPEC_VERSION` states 0.2; `INPUT_NOT_TRACKED`'s input is written after the
      last commit; `MISSING_INPUT_FILE`'s isn't written;
    - `COMMIT_NOT_ANCESTOR` declares its own top at a commit of another branch.

    `NOT_IN_REPOSITORY` is copied out of its repository by its test, and `MISSING_TOP_ANALYSIS`'s
    analysis is in a folder below the top of its repository."""
    folder = tmp_path_factory.mktemp("cases")
    for code, case in CASES.items():
        top = folder / code.lower()
        files = {"astra.yaml": text(case.root), **case.files}
        if code == "UNSUPPORTED_SPEC_VERSION":
            files["astra.yaml"] = text(OUTPUT).replace("0.1.0", "0.2.0")
        if code == "MISSING_TOP_ANALYSIS":
            files = {"analysis/astra.yaml": files.pop("astra.yaml")}
        if code == "COMMIT_NOT_ANCESTOR":
            files["astra.yaml"] = MINIMAL
        repository(top, files)
    top = folder / "commit_not_ancestor"
    git(top, "checkout", "--quiet", "-b", "side")
    side = head(repository(top, {"side.txt": "a commit of another branch\n"}))
    git(top, "checkout", "--quiet", "-")
    root = CASES["COMMIT_NOT_ANCESTOR"].root.replace("{side}", side)
    repository(top, {"astra.yaml": text(root)})
    (folder / "input_not_tracked" / "data").mkdir()
    (folder / "input_not_tracked" / "data" / "input1.csv").write_text("1\n")
    return folder


VALIDATOR_CODES = Catalogue.load().codes("validator")


def test_every_validator_code_has_a_case() -> None:
    assert set(CASES) == set(VALIDATOR_CODES)


def test_every_validator_code_is_checked() -> None:
    """`unchecked` is empty."""
    assert validate.unchecked(Catalogue.load()) == ()


@pytest.mark.parametrize("code", VALIDATOR_CODES)
def test_the_validator_reports_each_code(
    code: str, cases: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = cases / code.lower()
    if code == "NOT_IN_REPOSITORY":
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
        folder = Path(shutil.copytree(folder, tmp_path / "outside", ignore=_git))
    report = api.validate(folder, offline=True)
    reported = {
        (d.code, d.location.pointer) for d in report.diagnostics if d.location.commit is None
    }
    assert (code, CASES[code].pointer) in reported, reported


def _git(folder: str, names: list[str]) -> list[str]:
    """What copying a repository's working tree out of it leaves behind: its `.git`."""
    return [name for name in names if name == ".git"]
