"""A commit read through `CommitReader`: each entry as the commit's tree holds it and each file
the blob git stores, a symlink never followed, what its tree tracks, and the folder a path
leads to, through a gitlink at the commit it records; and a submodule's URL resolved as git
resolves it. A commit fetched once and kept is tested through the rules on analyses from a
commit (`test_commits`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra._internal.sources.git import Repository
from astra._internal.sources.reader import CommitReader, Entry
from astra._internal.sources.remote import Remotes, resolve
from tests.conftest import git, repository


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> tuple[CommitReader, Path]:
    """A commit with two files whose names differ in case, a symlink to one and to their
    folder, and a submodule; then the working tree changed after it."""
    library = repository(tmp_path_factory.mktemp("library"), {"astra.yaml": "x\n"})
    top = repository(tmp_path_factory.mktemp("tree"), {"data/a.csv": "1\n", "data/A.csv": "2\n"})
    (top / "link.csv").symlink_to("data/a.csv")
    (top / "linked").symlink_to("data")
    git(top, "submodule", "--quiet", "add", str(library), "library")
    repository(top, {})
    commit = git(top, "rev-parse", "HEAD").strip()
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


def test_tracked_is_in_the_commits_tree_through_no_gitlink(
    tree: tuple[CommitReader, Path],
) -> None:
    """A file or a symlink of the commit's tree is tracked; one in a submodule isn't, nor one
    that isn't there."""
    reader, _ = tree
    paths = ["data/a.csv", "link.csv", "library/astra.yaml", "data/new.csv", "data"]
    assert reader.tracked(paths) == {"data/a.csv", "link.csv"}


def test_a_folder_lists_its_entries_as_they_are_spelled(tree: tuple[CommitReader, Path]) -> None:
    """The commit's entries, whatever the working tree holds since; none for what is no
    folder."""
    reader, _ = tree
    assert sorted(reader.names("data")) == ["A.csv", "a.csv"]
    assert "library" in reader.names("") and "linked" in reader.names("")
    assert reader.names("data/a.csv") == reader.names("nothere") == reader.names("linked") == ()


def test_a_gitlink_is_entered_at_the_commit_it_records(tree: tuple[CommitReader, Path]) -> None:
    """`enter` gives the reader of the tree that holds a folder: the commit's own for a folder
    of it, and for a gitlink the submodule's, at the commit the gitlink records, with the
    gitlink it came through. A file, a symlink and nothing lead to no folder."""
    reader, top = tree
    assert reader.enter("") == (reader, "") and reader.enter("data") == (reader, "data")
    assert reader.gitlink("library") and not reader.gitlink("data")
    found = reader.enter("library")
    assert found is not None
    inner, path = found
    assert (path, inner.commit) == ("", git(top / "library", "rev-parse", "HEAD").strip())
    assert inner.mount == (reader, "library")
    assert inner.read("astra.yaml") == b"x\n"
    assert reader.enter("data/a.csv") is reader.enter("linked") is reader.enter("nothere") is None


@pytest.mark.parametrize(
    ("base", "url", "resolved"),
    [
        (
            "https://example.org/group/project.git",
            "../library.git",
            "https://example.org/group/library.git",
        ),
        (
            "https://example.org/group/project.git/",
            "./library",
            "https://example.org/group/project.git/library",
        ),
        (
            "https://example.org/group/project",
            "../../other/library/",
            "https://example.org/other/library",
        ),
        (
            "git@example.org:group/project.git",
            "../library.git",
            "git@example.org:group/library.git",
        ),
        ("git@example.org:project.git", "../library.git", "git@example.org:library.git"),
        ("/srv/git/project", "../library", "/srv/git/library"),
        ("/srv/git/project", "https://example.org/library.git", "https://example.org/library.git"),
        ("/srv/git/project", "/srv/elsewhere/library", "/srv/elsewhere/library"),
    ],
)
def test_a_relative_submodule_url_resolves_as_git_resolves_it(
    base: str, url: str, resolved: str
) -> None:
    """`./` and `../` resolve against the superproject's remote, each `../` removing its last
    segment, or an scp-like remote's path after its `:`."""
    assert resolve(base, url) == resolved
