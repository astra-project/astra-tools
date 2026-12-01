"""Analyses from another commit or repository: `COMMIT_NOT_FOUND`, `COMMIT_NOT_ANCESTOR` and
`REMOTE_UNREACHABLE`; an analysis from a commit validated with the stack that declares it, each
rule it breaks reported once, at its place in that commit's files; `MISSING_DECLARED_ANALYSIS`,
`DECLARATION_OUTSIDE_REPOSITORY`, `MISPLACED_INPUT` and `MISSING_INPUT_FILE` where they meet a
commit; and what a declaration that can't be read leaves unchecked. Another local repository,
reached by a `file://` URL, stands for a remote."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from click.testing import CliRunner

from astra import api
from astra._internal.analysis.resolve import read
from astra._internal.analysis.stack import bind
from astra._internal.results.history import History
from astra._internal.sources.reader import worktree
from astra._internal.sources.remote import Remotes
from astra.cli import main
from tests.conftest import MINIMAL, git, repository

NOWHERE = "file:///nowhere/at/all.git"
"""A remote no commit can be got from."""

ZERO = "0" * 40
"""A full commit id that no repository has."""


def declaring(analyses: str, reads: str | None = None) -> str:
    """An analysis that declares `analyses` (a flow map), whose output reads `reads` (a flow
    list) if given."""
    text = (
        MINIMAL
        if reads is None
        else MINIMAL.replace("    recipe:", f"    inputs: {reads}\n    recipe:")
    )
    return text + f"analyses: {analyses}\n"


def reading(paths: dict[str, str]) -> str:
    """An analysis with an input at each path, by id."""
    inputs = ", ".join(f"{id_}: {{path: {path}}}" for id_, path in paths.items())
    return MINIMAL + f"inputs: {{{inputs}}}\n"


UNRESOLVED = MINIMAL.replace("    recipe:", "    inputs: [nothing]\n    recipe:")
"""An analysis whose output reads an address that names nothing."""


def commit(top: Path, files: dict[str, str | bytes], remove: tuple[str, ...] = ()) -> str:
    """Commit `files`, less `remove`, in the repository at `top`, and give the commit's id."""
    for path in remove:
        (top / path).unlink()
    repository(top, files)
    return git(top, "rev-parse", "HEAD").strip()


def found(report: api.ValidationReport) -> set[tuple[str, str, str, str | None]]:
    return {
        (d.code, d.location.file, d.location.pointer, d.location.commit) for d in report.diagnostics
    }


@pytest.fixture(scope="module")
def shared_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """A cache for the reports the module's fixtures share, outside every repository."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ASTRA_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
        yield


# --- from a remote: REMOTE_UNREACHABLE, the rules at a commit, MISSING_DECLARED_ANALYSIS ---


@pytest.fixture(scope="module")
def upstream(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """A repository of its own, with a commit for each case, by name, and its `url`."""
    top = tmp_path_factory.mktemp("upstream")
    commits = {"url": top.as_uri()}
    commits["valid"] = commit(
        top, {"astra.yaml": reading({"input1": "data/input1.csv"}), "data/input1.csv": "1\n"}
    )
    commits["older"] = commit(
        top, {"astra.yaml": declaring(f"{{before: {{path: ., commit: '{commits['valid']}'}}}}")}
    )
    commits["unresolved"] = commit(top, {"astra.yaml": UNRESOLVED})
    commits["unsupported"] = commit(top, {"astra.yaml": MINIMAL.replace("0.1.0", "0.2.0")})
    commits["schema"] = commit(top, {"astra.yaml": MINIMAL + "name: x\n"})
    commits["staged"] = commit(
        top, {"astra.yaml": declaring("{stage: {path: stage}}"), "stage/astra.yaml": UNRESOLVED}
    )
    commits["wrong"] = commit(
        top, {"astra.yaml": declaring(f"{{before: {{path: ., commit: '{ZERO}'}}}}")}
    )
    commits["empty"] = commit(top, {"notes.txt": "no analysis\n"}, remove=("astra.yaml",))
    return commits


@pytest.fixture(scope="module")
def broken(
    shared_cache: None, upstream: dict[str, str], tmp_path_factory: pytest.TempPathFactory
) -> api.ValidationReport:
    """An analysis declaring a commit of `upstream` for each way of breaking a rule, and commits
    that can't be got, with addresses through them."""
    url = upstream["url"]
    names = ("unresolved", "unsupported", "schema", "staged", "wrong", "empty")
    analyses = [f"{name}: {{url: '{url}', commit: '{upstream[name]}'}}" for name in names]
    analyses += [
        f"gone: {{url: '{NOWHERE}', commit: '{ZERO}'}}",
        f"twice: {{url: '{NOWHERE}', commit: '{ZERO}'}}",
        f"unknown: {{url: '{url}', commit: '{ZERO}'}}",
    ]
    text = declaring("{" + ", ".join(analyses) + "}", "[gone.result, unknown.result, empty.x]")
    return api.validate(repository(tmp_path_factory.mktemp("root"), {"astra.yaml": text}))


def test_a_commit_that_cant_be_got_breaks_remote_unreachable(
    broken: api.ValidationReport,
) -> None:
    """A URL nothing answers at, a commit the remote hasn't, and two declarations of one commit,
    each reported once; and a `path` with a `commit` in a file read from a remote, got from that
    remote (`wrong`'s, further in). None is checked by MISSING_DECLARED_ANALYSIS, and no address
    through them by UNRESOLVED_ADDRESS."""
    unreachable = {item for item in found(broken) if item[0] == "REMOTE_UNREACHABLE"}
    assert unreachable == {
        ("REMOTE_UNREACHABLE", "astra.yaml", f"/analyses/{name}", None)
        for name in ("gone", "twice", "unknown", "wrong")
    }
    assert not any(
        "/gone" in item[2] or "/unknown" in item[2] for item in found(broken) - unreachable
    )


def test_a_must_broken_at_a_commit_is_reported_once_at_its_place(
    broken: api.ValidationReport, upstream: dict[str, str]
) -> None:
    """An analysis from a commit is validated with the stack: each rule it breaks is reported at
    its place in the commit's file, with the commit and the URL, a schema rule too, and one
    broken in a sub-analysis it declares; nothing is reported on the declaration."""
    inside = {item for item in found(broken) if item[3] is not None}
    assert inside >= {
        ("UNRESOLVED_ADDRESS", "astra.yaml", "/outputs/result/inputs/0", upstream["unresolved"]),
        ("UNKNOWN_FIELD", "astra.yaml", "", upstream["schema"]),
        ("UNRESOLVED_ADDRESS", "stage/astra.yaml", "/outputs/result/inputs/0", upstream["staged"]),
    }
    for name in ("unresolved", "schema", "staged"):
        assert not any(item[2] == f"/analyses/{name}" for item in found(broken))
    (there,) = [d for d in broken.diagnostics if d.location.commit == upstream["unresolved"]]
    assert there.level == "error" and there.related == ()
    assert there.location.url == upstream["url"]
    assert (there.location.line, there.location.column) == (6, 14)


LIBRARY = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}, b: {}}
outputs:
  out:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python make.py '{decisions.d}' '{output}'
"""
"""A sub-analysis whose `out` has results per universe."""

OWN_UNIVERSE = """\
spec_version: "0.1.0"
analyses:
  lib: {path: lib}
decisions:
  e:
    options: {a: {}, b: {}}
outputs:
  result:
    type: metric
    format: json
    inputs: [lib.out]
    recipe:
      command: python make.py '{inputs.lib.out}' '{output}'
  other:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  uses_e:
    type: metric
    format: json
    decisions: [e]
    recipe:
      command: python make.py '{decisions.e}' '{output}'
universes:
  u1:
    decisions: {e: a}
"""
"""An analysis whose `u1` sets its own `e` but not `lib.d`, a decision of its sub-analysis
`lib`, whose `out` its `result` reads."""


def test_a_universe_of_an_analysis_from_a_commit_sets_its_decisions_there(
    tmp_path: Path,
) -> None:
    """`remote`'s universes set every decision of `remote` and its sub-analyses at its commit:
    its `u1` leaves `lib.d` unset, reported at its place in the commit's file, though this
    analysis reads only `remote`'s `other`, which has one result. Once `u1` sets it, nothing is
    reported."""
    files = {"astra.yaml": OWN_UNIVERSE, "lib/astra.yaml": LIBRARY}
    remote = repository(tmp_path / "remote", files)
    root = tmp_path / "root"
    for setting, missing in (("{e: a}", True), ("{e: a, lib.d: b}", False)):
        head = commit(remote, {"astra.yaml": OWN_UNIVERSE.replace("{e: a}", setting)})
        text = declaring(
            f"{{remote: {{url: '{remote.as_uri()}', commit: '{head}'}}}}", "[remote.other]"
        )
        report = api.validate(repository(root, {"astra.yaml": text}))
        place = ("MISSING_DECISION", "astra.yaml", "/universes/u1/decisions", head)
        assert found(report) == ({place} if missing else set())


PINNING = """\
spec_version: "0.1.0"
analyses:
  remote: {{url: '{url}', commit: '{commit}'}}
outputs:
  result:
    type: metric
    format: json
    inputs: [remote.result#{pin}]
    recipe:
      command: python make.py '{{inputs.remote.result#{pin}}}' '{{output}}'
universes:
  u1: {{}}
"""
"""An analysis with a universe `u1` that reads `remote`'s `result` pinned to `{pin}`."""


def test_a_pin_through_a_commit_names_a_universe_of_the_analysis_read_there(
    tmp_path: Path,
) -> None:
    """`#v1` names `remote`'s own `v1`, at its commit, though this analysis has none; `#u1`
    names nothing, though this analysis has a `u1`: a pin resolves at the analysis at the top of
    the repository its element is read from."""
    remote = repository(
        tmp_path / "remote", {"astra.yaml": OWN_UNIVERSE.replace("{e: a}", "{e: a, lib.d: b}")}
    )
    remote = repository(remote, {"lib/astra.yaml": LIBRARY})
    remote_text = (remote / "astra.yaml").read_text().replace("  u1:", "  v1:")
    head = commit(remote, {"astra.yaml": remote_text})
    root = tmp_path / "root"
    for pin, expected in (("v1", set()), ("u1", {"UNKNOWN_PIN_UNIVERSE"})):
        text = PINNING.format(url=remote.as_uri(), commit=head, pin=pin)
        report = api.validate(repository(root, {"astra.yaml": text}))
        assert {d.code for d in report.diagnostics} == expected


def test_a_file_whose_version_has_no_schema_is_reported_in_that_file(
    broken: api.ValidationReport, upstream: dict[str, str]
) -> None:
    """UNSUPPORTED_SPEC_VERSION is reported in the commit's file, and nothing on the
    declaration."""
    commit = upstream["unsupported"]
    assert ("UNSUPPORTED_SPEC_VERSION", "astra.yaml", "/spec_version", commit) in found(broken)
    assert not any(item[2] == "/analyses/unsupported" for item in found(broken))


def test_a_url_whose_top_holds_no_analysis_breaks_missing_declared_analysis(
    broken: api.ValidationReport,
) -> None:
    """The folder a `url` names is the top of its repository, which holds an astra.yaml file.
    Its analysis is undetermined, so nothing through it is checked."""
    assert ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/empty/url", None) in found(broken)
    assert not any(
        item[2] in ("/analyses/empty", "/outputs/result/inputs/2") for item in found(broken)
    )


def test_nothing_else_is_reported(broken: api.ValidationReport) -> None:
    assert len(broken.diagnostics) == len(found(broken)) == 9
    assert not broken.valid


def test_a_commit_of_a_remote_with_a_valid_analysis_keeps_every_rule(
    tmp_path: Path, upstream: dict[str, str]
) -> None:
    """`up` is the top of the remote's repository at the commit, whose input and output
    the root reads; `older` declares a `path` and an earlier `commit`, got from the remote its
    file was read from, an ancestor of the commit the declaration is in."""
    url = upstream["url"]
    analyses = (
        f"{{up: {{url: '{url}', commit: '{upstream['valid']}'}}, "
        f"older: {{url: '{url}', commit: '{upstream['older']}'}}}}"
    )
    text = declaring(analyses, "[up.result, up.input1, older.before.result]")
    report = api.validate(repository(tmp_path, {"astra.yaml": text}))
    assert (report.diagnostics, report.valid) == ((), True)


def test_a_commit_kept_from_an_earlier_fetch_counts_as_got(tmp_path: Path) -> None:
    """Once fetched, the commit is got, though the remote is gone, and offline; offline, nothing
    is fetched."""
    remote = repository(tmp_path / "remote", {"astra.yaml": MINIMAL})
    head = git(remote, "rev-parse", "HEAD").strip()
    text = declaring(f"{{up: {{url: '{remote.as_uri()}', commit: '{head}'}}}}", "[up.result]")
    root = repository(tmp_path / "root", {"astra.yaml": text})
    runner = CliRunner()
    first = runner.invoke(main, ["validate", str(root), "--offline"], prog_name="astra")
    assert first.exit_code == 1 and "REMOTE_UNREACHABLE" in first.stdout
    assert runner.invoke(main, ["validate", str(root)], prog_name="astra").exit_code == 0
    remote.rename(tmp_path / "gone")
    assert api.validate(root).diagnostics == ()
    assert runner.invoke(main, ["validate", str(root), "--offline"]).exit_code == 0


def test_offline_no_question_of_an_analysis_fetches_from_a_remote(tmp_path: Path) -> None:
    """`offline`, `resolve`, `check`, binding and the history fetch nothing, as `validate`: a
    remote's commit that was never got leaves the analysis invalid, and one kept from an earlier
    fetch is read, though the remote is gone."""
    remote = repository(tmp_path / "remote", {"astra.yaml": MINIMAL})
    head = git(remote, "rev-parse", "HEAD").strip()
    text = declaring(f"{{up: {{url: '{remote.as_uri()}', commit: '{head}'}}}}", "[up.result]")
    root = repository(tmp_path / "root", {"astra.yaml": text})
    with pytest.raises(api.InvalidAnalysisError):
        api.resolve(root, offline=True)
    with pytest.raises(api.InvalidAnalysisError):
        read(root, Remotes(offline=True))  # what `astra history` reads
    with pytest.raises(api.InvalidAnalysisError) as raised:
        api.status(root, offline=True)
    errors = [d.code for d in raised.value.report.diagnostics if d.level == "error"]
    assert errors == ["REMOTE_UNREACHABLE"]
    unreached = bind(worktree(root), remotes=Remotes(offline=True))[0]
    assert unreached is not None and len(list(unreached.determined())) == 1
    assert len(api.resolve(root).results) == 2  # fetched
    remote.rename(tmp_path / "gone")
    resolved = api.resolve(root, offline=True)
    # `up`'s result is a result from a commit, and the root's reads it there.
    assert [(r.id, r.place.address, r.command) for r in resolved.results] == [
        ("up:result", "result", None),
        ("result", "result", None),
    ]
    assert resolved.analyses[1].commit == api.Commit(head, remote.as_uri())
    assert list(api.status(root, offline=True).statuses) == ["up:result", "result"]
    reached = bind(worktree(root), remotes=Remotes(offline=True))[0]
    assert reached is not None and len(list(reached.determined())) == 2
    offline = Remotes(offline=True)
    assert History(read(root, offline), offline).timeline("result") == ()


def test_a_commit_further_in_is_reported_on_the_outermost_declaration(tmp_path: Path) -> None:
    """The analysis declares `stage` by path, `stage` declares `upstream` by url, and `upstream`
    declares `nested` by url, whose commit can't be got: the error is on `stage`'s declaration
    of `upstream`. Only `nested` is undetermined: `upstream`'s MISSING_DECLARED_ANALYSIS and
    addresses into it are checked."""
    nested = f"nested: {{url: '{NOWHERE}', commit: '{ZERO}'}}, gone: {{path: nothere}}"
    remote = repository(
        tmp_path / "remote", {"astra.yaml": declaring(f"{{{nested}}}", "[nested.result]")}
    )
    head = git(remote, "rev-parse", "HEAD").strip()
    stage = declaring(
        f"{{upstream: {{url: '{remote.as_uri()}', commit: '{head}'}}}}",
        "[upstream.result, upstream.nothing]",
    )
    files = {"astra.yaml": declaring("{stage: {path: stage}}"), "stage/astra.yaml": stage}
    report = api.validate(repository(tmp_path / "root", files))
    assert found(report) == {
        ("REMOTE_UNREACHABLE", "stage/astra.yaml", "/analyses/upstream", None),
        ("UNRESOLVED_ADDRESS", "stage/astra.yaml", "/outputs/result/inputs/1", None),
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/gone/path", head),
    }


def test_the_cli_shows_a_commits_file_with_its_commit(
    upstream: dict[str, str], tmp_path: Path
) -> None:
    """Text grouped by file, a file read at a commit named with it; `--json`
    gives each location's commit and URL, and nothing is reported in the working tree."""
    url, commit = upstream["url"], upstream["unresolved"]
    text = declaring(f"{{up: {{url: '{url}', commit: '{commit}'}}}}")
    root = repository(tmp_path, {"astra.yaml": text})
    result = CliRunner().invoke(main, ["validate", str(root)], prog_name="astra")
    assert result.exit_code == 1
    assert f"astra.yaml at {commit} from {url}\n" in result.stdout
    result = CliRunner().invoke(main, ["validate", str(root), "--json"], prog_name="astra")
    locations = [d["location"] for d in json.loads(result.stdout)["diagnostics"]]
    assert {(at.get("commit"), at.get("url")) for at in locations} == {(commit, url)}


# --- in the declaring repository: COMMIT_NOT_FOUND, COMMIT_NOT_ANCESTOR, and the rest at a commit


@pytest.fixture(scope="module")
def history(
    shared_cache: None, tmp_path_factory: pytest.TempPathFactory
) -> tuple[api.ValidationReport, dict[str, str]]:
    """An analysis declaring itself, and others, at commits of its own repository, each for a
    way of breaking a rule there."""
    top = tmp_path_factory.mktemp("history")
    data = repository(tmp_path_factory.mktemp("data"), {"x.csv": "1\n"})
    commits = {"base": commit(top, {"astra.yaml": MINIMAL})}
    git(top, "switch", "--quiet", "--create", "side")
    commits["side"] = commit(top, {"astra.yaml": MINIMAL + "label: side\n"})
    git(top, "switch", "--quiet", "-")
    commits["reserved"] = commit(
        top, {"astra.yaml": reading({"x": "results/x.csv"}), "results/x.csv": "1\n"}
    )
    git(top, "submodule", "--quiet", "add", str(data), "data")
    commits["submodule"] = commit(top, {"astra.yaml": reading({"x": "data/x.csv"})})
    commits["inner"] = commit(
        top, {"astra.yaml": declaring(f"{{gone: {{path: ., commit: '{ZERO}'}}}}")}
    )
    commits["late"] = commit(
        top, {"astra.yaml": declaring(f"{{side: {{path: ., commit: '{commits['side']}'}}}}")}
    )
    at = {name: f"{{path: ., commit: '{commits[name]}'}}" for name in commits}
    analyses = (
        f"{{zero: {{path: ., commit: '{ZERO}'}}, sha256: {{path: ., commit: '{'f' * 64}'}}, "
        f"side: {at['side']}, later: {{path: later, commit: '{commits['base']}'}}, "
        f"up: {{path: .., commit: '{commits['base']}'}}, reserved: {at['reserved']}, "
        f"submodule: {at['submodule']}, inner: {at['inner']}, late: {at['late']}}}"
    )
    (top / "later").mkdir()
    (top / "later" / "astra.yaml").write_text(MINIMAL)  # in the working tree, not at the commit
    (top / "astra.yaml").write_text(declaring(analyses, "[zero.result]"))
    return api.validate(top), commits


def test_a_commit_the_repository_hasnt_breaks_commit_not_found(
    history: tuple[api.ValidationReport, dict[str, str]],
) -> None:
    """A `path` with a `commit`, in a file not read from a remote, names a commit of the
    repository that holds the declaring file: in the working tree, and in a file read at a
    local commit. Neither MISSING_DECLARED_ANALYSIS nor COMMIT_NOT_ANCESTOR is checked on it,
    nor any address through it."""
    report, commits = history
    assert {item for item in found(report) if item[0] == "COMMIT_NOT_FOUND"} == {
        ("COMMIT_NOT_FOUND", "astra.yaml", "/analyses/zero/commit", None),
        ("COMMIT_NOT_FOUND", "astra.yaml", "/analyses/sha256/commit", None),
        ("COMMIT_NOT_FOUND", "astra.yaml", "/analyses/gone/commit", commits["inner"]),
    }
    assert not any(
        item[2] in ("/analyses/zero", "/outputs/result/inputs/0") for item in found(report)
    )
    (inside,) = [d for d in report.diagnostics if d.location.commit == commits["inner"]]
    assert inside.location.url is None  # a local commit came from no remote


def test_a_commit_off_the_history_breaks_commit_not_ancestor(
    history: tuple[api.ValidationReport, dict[str, str]],
) -> None:
    """COMMIT_NOT_ANCESTOR: the commit should be an ancestor of HEAD, for a
    declaration in the working tree, or of the commit the declaration is in. A SHOULD: a
    warning, so nothing else is reported on `late`."""
    report, commits = history
    assert {d for d in report.diagnostics if d.code == "COMMIT_NOT_ANCESTOR"} == {
        d for d in report.diagnostics if d.level == "warning"
    }
    assert {item for item in found(report) if item[0] == "COMMIT_NOT_ANCESTOR"} == {
        ("COMMIT_NOT_ANCESTOR", "astra.yaml", "/analyses/side/commit", None),
        ("COMMIT_NOT_ANCESTOR", "astra.yaml", "/analyses/side/commit", commits["late"]),
    }
    assert not any(item[2] == "/analyses/late" for item in found(report))


def test_a_folder_read_at_its_commit(history: tuple[api.ValidationReport, dict[str, str]]) -> None:
    """A declaration with a `commit` names the top of its repository at that commit: `later`,
    below it, names nothing (MISSING_DECLARED_ANALYSIS), whatever the working tree holds there;
    and `..` goes above the top (DECLARATION_OUTSIDE_REPOSITORY)."""
    report, _ = history
    assert found(report) >= {
        ("MISSING_DECLARED_ANALYSIS", "astra.yaml", "/analyses/later/path", None),
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/analyses/up/path", None),
    }
    assert not any(item[2] in ("/analyses/later", "/analyses/up") for item in found(report))


def test_an_input_is_judged_at_its_commit(
    history: tuple[api.ValidationReport, dict[str, str]],
) -> None:
    """Read at a commit: an input in `results/` (MISPLACED_INPUT), and one in a plain data
    submodule, which is no file of that commit's tree, as nothing is read through a gitlink
    (MISSING_INPUT_FILE); each reported once, at its commit."""
    report, commits = history
    assert found(report) >= {
        ("MISPLACED_INPUT", "astra.yaml", "/inputs/x/path", commits["reserved"]),
        ("MISSING_INPUT_FILE", "astra.yaml", "/inputs/x/path", commits["submodule"]),
    }
    assert not any(
        item[2] in ("/analyses/reserved", "/analyses/submodule") for item in found(report)
    )


def test_nothing_else_is_reported_at_the_commits(
    history: tuple[api.ValidationReport, dict[str, str]],
) -> None:
    report, _ = history
    assert len(report.diagnostics) == len(found(report)) == 9


def test_a_commit_fetched_into_the_repository_is_found_then(tmp_path: Path) -> None:
    """COMMIT_NOT_FOUND, in a file read at a local commit, reads the repository that holds it,
    which can come to have the commit. `prev` declares `side`, missing at first, and found once
    it is fetched, with the warning that `side` isn't in its history."""
    other = repository(tmp_path / "other", {"astra.yaml": MINIMAL})
    side = git(other, "rev-parse", "HEAD").strip()
    top = tmp_path / "top"
    first = commit(top, {"astra.yaml": declaring(f"{{side: {{path: ., commit: '{side}'}}}}")})
    commit(top, {"astra.yaml": declaring(f"{{prev: {{path: ., commit: '{first}'}}}}")})
    assert found(api.validate(top)) == {
        ("COMMIT_NOT_FOUND", "astra.yaml", "/analyses/side/commit", first)
    }
    git(top, "fetch", "--quiet", str(other), "HEAD")
    assert found(api.validate(top)) == {
        ("COMMIT_NOT_ANCESTOR", "astra.yaml", "/analyses/side/commit", first)
    }


def test_an_earlier_commit_of_the_history_keeps_every_rule(tmp_path: Path) -> None:
    """`previous` names the analysis itself at an earlier commit, and its sub-analysis `stage`
    is reached through it: an input and a folder removed since are there, tracked in that
    commit's tree, and the commit is an ancestor of HEAD."""
    top = tmp_path / "repo"
    files = {
        "astra.yaml": reading({"old": "data/old.csv"}) + "analyses: {stage: {path: stage}}\n",
        "data/old.csv": "1\n",
        "stage/astra.yaml": MINIMAL,
    }
    first = commit(top, files)
    text = declaring(
        f"{{previous: {{path: ., commit: '{first}'}}}}", "[previous.old, previous.stage.result]"
    )
    commit(top, {"astra.yaml": text}, remove=("data/old.csv", "stage/astra.yaml"))
    report = api.validate(top)
    assert (report.diagnostics, report.valid) == ((), True)


def test_a_path_into_a_submodule_at_a_commit_breaks_declaration_outside_repository(
    tmp_path: Path,
) -> None:
    """At a commit, a submodule is the top of another repository, read through nothing: the
    analysis there declares `lib`, its gitlink, outside its repository, reported at its place in
    that commit's file. An analysis there is declared by `url` and a `commit`."""
    library = repository(tmp_path / "library", {"astra.yaml": MINIMAL})
    top = repository(tmp_path / "root", {"astra.yaml": declaring("{lib: {path: lib}}")})
    git(top, "submodule", "--quiet", "add", str(library), "lib")
    linked = commit(top, {})
    text = declaring(f"{{then: {{path: ., commit: '{linked}'}}}}")
    report = api.validate(repository(top, {"astra.yaml": text}))
    assert found(report) == {
        ("DECLARATION_OUTSIDE_REPOSITORY", "astra.yaml", "/analyses/lib/path", linked)
    }
