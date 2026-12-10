"""What `astra gha` writes: the workflow that runs the ASTRA action on a repository's
analysis, and the badges the action publishes, in the repository's README.

The action is astra-project/astra-action's reusable workflow. From a run on the default branch,
it publishes a badge for each question it answers to the branch `astra-badges` of the
repository. A README shows a badge by its address there, as a link to the workflow's runs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

WORKFLOW = ".github/workflows/astra.yml"
"""The workflow's path, from the top of the repository. The badges link to its runs."""

ACTION = "astra-project/astra-action/.github/workflows/astra.yml@v1"
"""The reusable workflow the workflow calls."""

READMES = ("README.md", "Readme.md", "readme.md")
"""The names a README in Markdown is found by at the top of a repository, in this order.
Where there is none, `README.md` is made."""

TWO = ("validity", "fair")
"""The badges shown by default: the validity of the analysis, and the data and the repository
summed up in one word."""

FULL = ("validity", "data", "repo")
"""The badges shown with `--full`: the validity, the data, and the repository."""

_ALT = {
    "validity": "ASTRA validity",
    "data": "ASTRA data",
    "repo": "ASTRA repository",
    "fair": "ASTRA FAIR",
}
"""Each badge's text, as astra-action's README gives it."""

_URL = re.compile(
    r"(?:(?:https?|git)://(?:[^@/]+@)?github\.com/"
    r"|ssh://(?:[^@/]+@)?github\.com(?::\d+)?/"
    r"|(?:[^@/:]+@)?github\.com:)"
    r"(?P<owner>[A-Za-z0-9-]+)/(?P<name>[A-Za-z0-9._-]+?)(?:\.git)?/?"
)
"""A URL of a repository on GitHub, as git is given one: over HTTPS, ssh (both spellings) or
git's own protocol."""

_IMAGE = (
    r"!\[[^\]\n]*\]\(https://"
    r"(?:github\.com/[\w.-]+/[\w.-]+/raw/|raw\.githubusercontent\.com/[\w.-]+/[\w.-]+/)"
    r"(?:refs/heads/)?astra-badges/(?:validity|data|repo|fair)\.svg(?:\?[^)\s]*)?\)"
)
_BADGE = re.compile(rf"[ \t]*(?:\[{_IMAGE}\]\([^)\s]*\)|{_IMAGE})")
"""An ASTRA badge, with the spaces before it: an image the branch `astra-badges` of a
repository on GitHub serves, alone or as a link, whatever its text and wherever it leads."""

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"#(?:[ \t]|\r?\n|$)")
_UNDERLINE = re.compile(r"=+[ \t]*\r?\n?")


def repository(url: str) -> str | None:
    """`OWNER/NAME`, the repository on GitHub that `url` names; None where it names none."""
    found = _URL.fullmatch(url.strip())
    return None if found is None else f"{found['owner']}/{found['name']}"


def workflow(branch: str) -> str:
    """The workflow, which runs the action at each push to `branch`, the default branch, and in
    each pull request. The action publishes the badges from the default branch alone, and
    `contents: write` lets it."""
    return f"""\
# Verifies the ASTRA analysis of this repository at each push to {branch} and in each pull
# request, and publishes its badges from {branch}: https://github.com/astra-project/astra-action
# `astra gha` writes this file.
name: ASTRA

on:
  push:
    branches: [{_scalar(branch)}]
  pull_request:

jobs:
  astra:
    permissions:
      contents: write
    uses: {ACTION}
"""


def badges(repository: str, *, full: bool) -> tuple[str, ...]:
    """The badges of `repository`, `OWNER/NAME`, as Markdown: validity and FAIR, or, `full`,
    validity, data and repository. Each links to the workflow's runs."""
    runs = f"https://github.com/{repository}/actions/workflows/astra.yml"
    return tuple(
        f"[![{_ALT[name]}](https://github.com/{repository}/raw/astra-badges/{name}.svg)]({runs})"
        for name in (FULL if full else TWO)
    )


def with_badges(readme: str | None, title: str, badges: Sequence[str]) -> str:
    """`readme`, the text of a README in Markdown, with `badges` in place of the ASTRA badges it
    shows: one to a line, where the first of those was, and the others gone. Where it shows
    none, they go after its title, a level-1 heading at its top, and otherwise at its top. A
    badge in a fenced block is code, and is left as it is. Where there is no README, one is
    made, with `title` as its heading.

    The text given back is given back unchanged: a README that shows the badges, one to a
    line, is left as it is."""
    if readme is None:
        return f"# {title}\n\n" + "".join(f"{badge}\n" for badge in badges)
    newline = "\r\n" if "\r\n" in readme else "\n"
    group = [f"{badge}{newline}" for badge in badges]
    lines: list[str] = []
    at: int | None = None  # where the badges go
    fence: str | None = None  # the character of the fence of the block of code the line is in
    for line in readme.splitlines(keepends=True):
        opened = _FENCE.match(line)
        if fence is not None:
            if opened is not None and opened[1][0] == fence:
                fence = None
            lines.append(line)
            continue
        if opened is not None:
            fence = opened[1][0]
            lines.append(line)
            continue
        found = _BADGE.search(line)
        if found is None:
            lines.append(line)
            continue
        first = not line[: found.start()].strip()  # nothing but spaces before the badge
        rest = _BADGE.sub("", line)
        if first:
            rest = rest.lstrip(" \t")
        if not rest.strip():  # the line held nothing but ASTRA badges
            if at is None:
                at = len(lines)
            continue
        if at is None:
            at = len(lines) if first else len(lines) + 1
            if not first and not rest.endswith("\n"):  # the badges go on the line after
                rest += newline
        lines.append(rest)
    if at is not None:
        return "".join([*lines[:at], *group, *lines[at:]])
    top = next((index for index, line in enumerate(lines) if line.strip()), None)
    if top is None:  # nothing but blank lines
        return "".join(group)
    if _HEADING.match(lines[top]):
        end = top + 1
    elif top + 1 < len(lines) and _UNDERLINE.fullmatch(lines[top + 1]):
        end = top + 2
    else:
        return "".join([*group, newline, *lines[top:]])
    head, tail = lines[:end], lines[end:]
    if not head[-1].endswith("\n"):
        head[-1] += newline
    if tail and tail[0].strip():
        tail = [newline, *tail]
    return "".join([*head, newline, *group, *tail])


_PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]*")
_SPECIAL = {"y", "yes", "n", "no", "on", "off", "true", "false", "null"}
"""The plain scalars YAML reads as something other than a string."""


def _scalar(branch: str) -> str:
    """`branch` as an item of a YAML flow sequence: plain where YAML reads it as the string it
    is, else in quotes."""
    if _PLAIN.fullmatch(branch) and branch.lower() not in _SPECIAL:
        return branch
    return json.dumps(branch, ensure_ascii=False)
