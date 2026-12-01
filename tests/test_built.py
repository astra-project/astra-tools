"""What the root plans where a pin goes through `previous`, the analysis's own folder at an
earlier commit.
"""

from __future__ import annotations

from pathlib import Path

from astra._internal.analysis.rules.context import Context
from astra._internal.analysis.stack import Element, Identity, bind
from astra._internal.documents.catalogue import Catalogue
from astra._internal.sources.git import Repository
from astra._internal.sources.reader import WorktreeReader
from tests.conftest import git, repository

PREVIOUS = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: python src/output1.py '{inputs.input1}' '{decisions.decision1}' '{output}'
universes:
  u1:
    decisions: {decision1: a}
"""
"""The analysis as it was at an earlier commit, with a `u1` of its own."""

COMPARED = """\
  compared:
    type: table
    format: csv
    inputs:
      - output1#u1
      - previous.output1#u1
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a}
"""


def test_a_pin_through_an_earlier_commit_names_that_commits_universe(tmp_path: Path) -> None:
    """Where `previous` names the analysis's own folder at a commit and both have a `u1`,
    `previous.output1#u1` names `previous`'s own `u1`, as `previous` is at the top of the
    repository at that commit, and plans `output1` there."""
    top = repository(tmp_path, {"astra.yaml": PREVIOUS, "data/input1.csv": "1\n"})
    commit = git(top, "rev-parse", "HEAD").strip()
    declared = f"analyses:\n  previous:\n    path: .\n    commit: {commit}\ninputs:\n"
    later = PREVIOUS.replace("inputs:\n", declared, 1).split("universes:\n")[0] + COMPARED
    repository(top, {"astra.yaml": later})
    stack = bind(WorktreeReader(top, Repository(top)), "")[0]
    assert stack is not None
    planned = Context(stack, Catalogue.load()).building.planned
    assert list(planned) == [
        (Element(Identity(""), "output", "output1"), Element(Identity(""), "universe", "u1")),
        (Element(Identity(""), "output", "compared"), None),
        (
            Element(Identity("", commit), "output", "output1"),
            Element(Identity("", commit), "universe", "u1"),
        ),
    ]
