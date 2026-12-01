"""Remote repositories, each in a store of its own in the cache.

A store is a bare repository, one per URL, into which each commit asked for is fetched without
its blobs (`git fetch --filter=blob:none`) and kept by a ref of its own, so that a commit is
fetched once: a commit kept from an earlier fetch counts as got.
Authentication is git's, and git never waits for a password. Offline, nothing is
fetched.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from astra._internal.sources import cache
from astra._internal.sources.git import Repository


@dataclass
class Remotes:
    """The stores one validation gets commits from, and what it has asked of them: each commit
    is asked for once."""

    offline: bool = False  # fetch nothing: read only the commits kept from earlier fetches
    _got: dict[tuple[str, str], Repository | None] = field(default_factory=dict, repr=False)

    def get(self, url: str, commit: str) -> Repository | None:
        """The store of `url`, holding `commit`, kept or fetched now; None where the commit
        can't be got (astra-tools' `REMOTE_UNREACHABLE`)."""
        if (url, commit) not in self._got:
            store = _store(url)
            got = store.has_commit(commit) or (not self.offline and store.fetch(commit))
            self._got[(url, commit)] = store if got else None
        return self._got[(url, commit)]

    @property
    def missed(self) -> bool:
        """Whether a commit asked for couldn't be got: what was read depends then on more than
        the commits that were."""
        return any(store is None for store in self._got.values())


def _store(url: str) -> Repository:
    """The store of `url` in the cache, made if need be: in a folder of its own, then moved
    into place, so that two processes never make one store together."""
    folder = cache.root() / "remotes"
    path = folder / hashlib.sha256(url.encode("utf-8")).hexdigest()
    if not path.is_dir():
        folder.mkdir(parents=True, exist_ok=True)
        made = Path(tempfile.mkdtemp(prefix=".tmp-", dir=folder))
        Repository.init_bare(made, url)
        try:
            made.rename(path)
        except OSError:  # another process made it first
            shutil.rmtree(made)
    return Repository(path)
