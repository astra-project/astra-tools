"""Stacks that several test modules share: a root reading `subanalysis`, which declares `inner`,
and `upstream`, a remote, in the universes its pins name."""

from __future__ import annotations

SUBANALYSIS = """\
spec_version: "0.1.0"
analyses:
  inner: {path: inner}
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
  unread:
    type: metric
    format: json
    decisions: [decision1, inner.decision2]
    recipe:
      command: >-
        python src/unread.py '{decisions.decision1}' '{decisions.inner.decision2}' '{output}'
"""
"""`subanalysis`, which declares `inner`, in its folder, and an output nothing reads, made with
`inner`'s decision, which the universes of the top of its repository then set."""

INNER = """\
spec_version: "0.1.0"
inputs:
  input2: {path: data/input2.csv}
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  output2:
    type: metric
    format: json
    inputs: [input2]
    decisions: [decision2]
    recipe:
      command: python src/output2.py '{inputs.input2}' '{decisions.decision2}' '{output}'
"""
"""`subanalysis`'s `inner`, with no universes of its own."""

UPSTREAM = {
    "astra.yaml": SUBANALYSIS
    + """\
universes:
  u1:
    decisions: {decision1: a, inner.decision2: b}
  v1:
    decisions: {decision1: b, inner.decision2: a}
""",
    "data/input1.csv": "2\n",
    "inner/astra.yaml": INNER,
    "inner/data/input2.csv": "3\n",
}
"""The files of `upstream`, a repository of its own: `subanalysis` at its top, whose own
universes set `inner`'s decision too."""

ROOT = """\
spec_version: "0.1.0"
analyses:
  subanalysis: {path: subanalysis}
  upstream: %s
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    inputs: [input1, subanalysis.output1]
    decisions: [decision1]
    recipe:
      command: >-
        python src/output1.py '{inputs.input1}' '{inputs.subanalysis.output1}'
        '{decisions.decision1}' '{output}'
  output5:
    type: table
    format: csv
    inputs:
      - subanalysis.output1#u1      # the root's u1
      - upstream.output1#v1         # upstream's v1
      - upstream.inner.output2#v1   # inner's output2, in upstream's v1
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    decisions: {decision1: a, subanalysis.decision1: a, subanalysis.inner.decision2: a}
  u2:
    decisions: {decision1: b, subanalysis.decision1: b, subanalysis.inner.decision2: b}
findings:
  insight1:
    claim: The decision of subanalysis changes its output.
    evidence: [{artifact: subanalysis.output1}]
"""
"""The root, with `output5`, and a finding citing `subanalysis.output1` without a pin; `%s` is
`upstream`'s declaration (`by_url`)."""

PINNING = {
    "data/input1.csv": "1\n",
    "subanalysis/astra.yaml": SUBANALYSIS,
    "subanalysis/data/input1.csv": "2\n",
    "subanalysis/inner/astra.yaml": INNER,
    "subanalysis/inner/data/input2.csv": "3\n",
}
"""The files of the stack whose root is `ROOT`, but the root's own."""
