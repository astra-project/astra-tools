"""astra-spec's source tree as the installed astra-spec was built from it: its conformance suite
(`conformance/`), its `examples/` and its test documents are the oracle. The published package
ships none of them, so the first run downloads them from GitHub, at the release's tag or, for an
astra-spec installed from a git commit (PEP 610), at that commit, and keeps them, one folder per
revision, in the user's cache. `ASTRA_SPEC_SOURCE` names a checkout of astra-spec to read
instead, for work on a revision that isn't pushed yet."""

from __future__ import annotations

import importlib.metadata
import io
import json
import os
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import pytest


def _revision() -> tuple[str, str]:
    """The revision of astra-spec's repository the installed astra-spec was built from, and
    where its archive is from the repository's URL: a commit, for one installed from git, and
    otherwise the tag of the release."""
    installed = importlib.metadata.distribution("astra-spec")
    direct = json.loads(installed.read_text("direct_url.json") or "{}")
    commit = direct.get("vcs_info", {}).get("commit_id")
    if commit is not None:
        return commit, f"archive/{commit}.tar.gz"
    tag = f"v{installed.version}"
    return tag, f"archive/refs/tags/{tag}.tar.gz"


TAG, _ARCHIVE = _revision()
"""The revision of astra-spec installed: its release's tag, or the commit it was built from."""

ARCHIVE = f"https://github.com/astra-project/astra-spec/{_ARCHIVE}"

KEPT = ("conformance/", "examples/", "tests/data/")
"""The folders of the source tree the tests read."""


def _source() -> Path:
    local = os.environ.get("ASTRA_SPEC_SOURCE")
    if local:
        return Path(local)
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    root = cache / "astra-tools-tests" / f"astra-spec-{TAG}"
    if root.is_dir():
        return root
    try:
        with urllib.request.urlopen(ARCHIVE, timeout=60) as response:
            data = response.read()
    except OSError as error:
        pytest.fail(f"could not download astra-spec {TAG} from {ARCHIVE}: {error}", pytrace=False)
    root.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=root.parent))
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members = []
            for member in archive.getmembers():
                _, _, inside = member.name.partition("/")  # below the archive's top folder
                if inside.startswith(KEPT):
                    member.name = inside
                    members.append(member)
            archive.extractall(staging, members=members, filter="data")
        os.replace(staging, root)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return root


SPEC = _source()
"""astra-spec's source tree at the installed release's tag (the folders in `KEPT`)."""

DOCUMENTS = SPEC / "tests" / "data"
"""The conformance suite's documents: `valid/` and `invalid/`."""
