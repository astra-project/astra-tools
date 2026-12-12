"""What `astra gha` writes: the workflow that runs the ASTRA action on a repository's
analysis, and the badges the action publishes, in the repository's README.

The action is astra-project/astra-action, as the GitHub Marketplace lists it: a step of the
workflow, after a checkout of the whole history. From a run on the default branch, it
publishes a badge for each question it answers to the branch `astra-badges` of the repository.
A README shows a badge by its address there, as a link to the workflow's runs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence

WORKFLOW = ".github/workflows/astra.yml"
"""The workflow's path, from the top of the repository. The badges link to its runs."""

README = "README.md"
"""The README made where a repository has none."""

_ACTION = "astra-project/astra-action@v1"
"""The action the workflow runs."""

_CHECKOUT = "actions/checkout@v7"
"""The checkout before it: the whole history, as a rule can name any commit of it, and the
submodules, as an analysis can be one."""

_DEFAULT_BRANCH = "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
"""Whether the run is on the default branch, the one run that publishes the badges."""

_ALT = {
    "validity": "ASTRA validity",
    "data": "ASTRA data",
    "repo": "ASTRA repository",
    "fair": "ASTRA FAIR",
}
"""Each badge, by the name of its image, with its text, as astra-action's README gives it."""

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
    rf"(?:refs/heads/)?astra-badges/(?:{'|'.join(_ALT)})\.svg(?:\?[^)\s]*)?\)"
)
_BADGE = re.compile(rf"(?<![ \t])[ \t]*(?:\[{_IMAGE}\]\([^)\s]*\)|{_IMAGE})")
"""An ASTRA badge, with the spaces before it: an image the branch `astra-badges` of a
repository on GitHub serves, alone or as a link, whatever its text and wherever it leads. The
spaces are matched from the first, so a long run of them is tried once."""

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"#(?:[ \t]|\r?\n|$)")
_UNDERLINE = re.compile(r"=+[ \t]*\r?\n?")


def repository(url: str) -> str | None:
    """`OWNER/NAME`, the repository on GitHub that `url` names; None where it names none."""
    found = _URL.fullmatch(url.strip())
    return None if found is None else f"{found['owner']}/{found['name']}"


def readme(names: Iterable[str]) -> str:
    """The README in Markdown among `names`, those at the top of a repository: the one named
    `README.md` in any case, that spelling first, as GitHub finds it whatever its case; or
    `README.md`, to be made, where there is none."""
    found = sorted(name for name in names if name.lower() == README.lower())
    return README if README in found or not found else found[0]


def workflow(branch: str) -> str:
    """The workflow, which runs the action at each push to `branch`, the default branch, and in
    each pull request. The action publishes the badges from a run on the repository's default
    branch alone, as GitHub names it at the run, and `contents: write` lets it. The branch is
    quoted, so YAML reads it as the string it is."""
    return f"""\
# Verifies the ASTRA analysis of this repository at each push to {branch} and in each pull
# request, and publishes its badges from {branch}: https://github.com/astra-project/astra-action
# `astra gha` writes this file.
name: ASTRA

on:
  push:
    branches: [{json.dumps(branch, ensure_ascii=False)}]
  pull_request:

jobs:
  astra:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: {_CHECKOUT}
        with:
          fetch-depth: 0
          submodules: recursive
          persist-credentials: false
      - uses: {_ACTION}
        with:
          badges: ${{{{ {_DEFAULT_BRANCH} }}}}
"""


def badges(repository: str, *, full: bool) -> tuple[str, ...]:
    """The badges of `repository`, `OWNER/NAME`, as Markdown: validity and FAIR, or, `full`,
    validity, data and repository. Each links to the workflow's runs."""
    runs = f"https://github.com/{repository}/actions/workflows/{WORKFLOW.rpartition('/')[2]}"
    return tuple(
        f"[![{_ALT[name]}](https://github.com/{repository}/raw/astra-badges/{name}.svg)]({runs})"
        for name in (("validity", "data", "repo") if full else ("validity", "fair"))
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
        readme = f"# {title}\n"
    newline = "\r\n" if "\r\n" in readme else "\n"
    group = [f"{badge}{newline}" for badge in badges]
    lines: list[str] = []
    at: int | None = None  # where the badges go
    fence: str | None = None  # the character of the fence of the block of code the line is in
    for line in readme.splitlines(keepends=True):
        opened = _FENCE.match(line)
        if opened is not None and fence in (None, opened[1][0]):  # a block opens or closes
            fence = None if fence else opened[1][0]
        found = None if fence or opened else _BADGE.search(line)
        if found is None:
            lines.append(line)
            continue
        after = bool(line[: found.start()].strip())  # other text is before the badge
        if at is None:
            at = len(lines) + 1 if after else len(lines)
        rest = _BADGE.sub("", line)
        if rest.strip():  # the line holds more than ASTRA badges
            lines.append(rest if after else rest.lstrip(" \t"))
    if at is None:  # it shows none: after its title, else at its top
        top = next((index for index, line in enumerate(lines) if line.strip()), len(lines))
        if lines[top:] and _HEADING.match(lines[top]):
            at = top + 1
        elif lines[top + 1 :] and _UNDERLINE.fullmatch(lines[top + 1]):
            at = top + 2
        else:
            at, lines = 0, lines[top:]
        if at:
            group.insert(0, newline)
        if lines[at:] and lines[at].strip():
            group.append(newline)
    if at and not lines[at - 1].endswith("\n"):  # the last line, with the badges after it
        lines[at - 1] += newline
    return "".join([*lines[:at], *group, *lines[at:]])
