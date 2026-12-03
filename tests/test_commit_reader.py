"""A commit read through `CommitReader`: each entry as the commit's tree holds it and each file
the blob git stores, a symlink never followed, a gitlink never crossed, and what its tree tracks.
A commit fetched once and kept is tested through the rules on analyses from a commit
(`test_commits`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra._internal.sources.git import Repository
from astra._internal.sources.reader import CommitReader, Entry
from astra._internal.sources.remote import Remotes
from tests.conftest import git, head, repository


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> tuple[CommitReader, Path]:
    """A commit with two files whose names differ in case, a symlink to one and to their
    folder, and a gitlink to another repository's commit; then the working tree changed after
    it."""
    library = repository(tmp_path_factory.mktemp("library"), {"astra.yaml": "x\n"})
    top = repository(tmp_path_factory.mktemp("tree"), {"data/a.csv": "1\n", "data/A.csv": "2\n"})
    (top / "link.csv").symlink_to("data/a.csv")
    (top / "linked").symlink_to("data")
    repository(top, {})
    git(top, "update-index", "--add", "--cacheinfo", f"160000,{head(library)},library")
    git(top, "commit", "--quiet", "--message", "gitlink")
    commit = head(top)
    (top / "data" / "a.csv").write_text("changed\n")
    (top / "data" / "new.csv").write_text("3\n")
    return CommitReader(Repository(top), commit, None, Remotes()), top


def test_a_path_names_the_entry_of_the_commits_tree(tree: tuple[CommitReader, Path]) -> None:
    """A path names an entry of the commit's tree, not of the working tree; names that differ in
    case are two paths."""
    reader, _ = tree
    assert reader.stat("data") == Entry("folder")
    assert (reader.read("data/a.csv"), reader.read("data/A.csv")) == (b"1\n", b"2\n")
    assert reader.stat("data/new.csv") is None
    assert reader.stat("") == Entry("folder")
    with pytest.raises(FileNotFoundError):
        reader.read("data")


def test_a_symlink_is_an_entry_and_is_never_followed(tree: tuple[CommitReader, Path]) -> None:
    """A symlink is neither a file nor a folder, and a path through one names nothing."""
    reader, _ = tree
    assert reader.stat("link.csv") == Entry("symlink", "data/a.csv")
    assert reader.stat("linked/a.csv") is None
    with pytest.raises(FileNotFoundError):
        reader.read("link.csv")


def test_a_gitlink_is_an_entry_and_is_never_crossed(tree: tuple[CommitReader, Path]) -> None:
    """A gitlink is neither a file nor a folder, and a path through one names nothing: what the
    submodule holds is no part of the commit's tree."""
    reader, _ = tree
    assert reader.stat("library") == Entry("gitlink")
    assert reader.stat("library/astra.yaml") is None
    with pytest.raises(FileNotFoundError):
        reader.read("library/astra.yaml")


def test_tracked_is_in_the_commits_tree_through_no_gitlink(
    tree: tuple[CommitReader, Path],
) -> None:
    """A file or a symlink of the commit's tree is tracked; one in a submodule isn't, nor one
    that isn't there."""
    reader, _ = tree
    paths = ["data/a.csv", "link.csv", "library/astra.yaml", "data/new.csv", "data"]
    assert reader.tracked(paths) == {"data/a.csv", "link.csv"}
