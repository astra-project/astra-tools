"""History: `timeline`, `lineage`, `find` and `get` over the git history of the records of the
results (`astra._internal.results.history.History`), and `astra history`.

The repository is the worked example with a few commits of records, records and bytes both
committed: built and committed (`first`); `data/input1.csv` changed, `output1` made again in
both universes and then `output2`, each with other bytes (`second`); then `output1` in `u2`
alone, in another environment (`third`).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra._internal.analysis.resolve import read
from astra._internal.results.hashing import Digest, digest_bytes
from astra._internal.results.history import History, NotInHistoryError, RequestError, Version
from astra._internal.sources.remote import Remotes
from astra.cli import main
from astra.model.provenance_record import ProvenanceRecord, RecordedInput
from tests.conftest import ENVIRONMENT, MINIMAL, build, git, head, remake, repository
from tests.test_resolve import TABLES
from tests.test_validate import WORKED_EXAMPLE

OTHER = api.Environment("urn:example:environment2")

FROM_COMMIT = """\
spec_version: "0.1.0"
analyses:
  %s
outputs:
  result:
    type: table
    format: csv
    inputs: [%s]
    recipe:
      command: python make.py {inputs} '{output}'
"""
"""A root that reads `lib`'s `once`, with one result: given a declaration (`id:` and a flow
map), of `lib` by `path` alone, or of the root's own top at a commit that holds their records,
which declares `lib`; and the address of `once`."""


def astra(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


def commit(top: Path) -> str:
    """Commit everything in the working tree `top`, and give the commit."""
    return head(repository(top, {}))


def history(top: Path) -> History:
    """The history of the records of the analysis in `top`, as `astra history` reads it."""
    remotes = Remotes()
    return History(read(top, remotes), remotes)


def record(version: Version | None) -> ProvenanceRecord:
    assert version is not None and isinstance(version.record, ProvenanceRecord)
    return version.record


def digest(recorded: ProvenanceRecord | RecordedInput) -> Digest:
    """The hash and size a record gives, of its result's bytes or of what an entry read."""
    return Digest(recorded.content_hash, recorded.size)


@dataclass(frozen=True)
class Recorded:
    top: Path
    built_from: str  # the commit the first records name, which holds none
    first: str
    second: str
    third: str


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Recorded:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ASTRA_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
        files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"}
        top = repository(tmp_path_factory.mktemp("history"), files)
        built_from = head(top)
        build(top)
        first = commit(top)
        (top / "data" / "input1.csv").write_text("2\n")
        remake(top, "output1#u1", b"output1#u1 2\n")
        remake(top, "output1#u2", b"output1#u2 2\n")
        remake(top, "output2", b"output2 2\n")
        second = commit(top)
        remake(top, "output1#u2", b"output1#u2 3\n", OTHER)
        third = commit(top)
    return Recorded(top, built_from, first, second, third)


@pytest.fixture
def copied(recorded: Recorded, tmp_path: Path) -> Path:
    """A copy of the recorded repository of the test's own."""
    return Path(shutil.copytree(recorded.top, tmp_path / "top", symlinks=True))


# --- timeline ---


def test_timeline_gives_each_version_of_a_record_newest_first(recorded: Recorded) -> None:
    """Each commit that changed the record at the result's place, and what the record says
    there: `output1#u2` was made three times, `output1#u1` twice."""
    kept = history(recorded.top)
    versions = kept.timeline("output1#u2")
    assert [v.commit for v in versions] == [recorded.third, recorded.second, recorded.first]
    assert [digest(record(v)) for v in versions] == [
        digest_bytes(b"output1#u2 3\n"),
        digest_bytes(b"output1#u2 2\n"),
        digest_bytes(b"output1#u2\n"),
    ]
    assert [record(v).generated_by.commit for v in versions] == [
        recorded.second,
        recorded.first,
        recorded.built_from,
    ]
    assert [record(v).generated_by.environment for v in versions] == [
        OTHER,
        ENVIRONMENT,
        ENVIRONMENT,
    ]
    assert {v.place.record for v in versions} == {".astra/records/u2/output1.json.json"}
    versions = kept.timeline("output1#u1")
    assert [v.commit for v in versions] == [recorded.second, recorded.first]


def test_timeline_says_where_a_version_isnt_a_valid_record(copied: Path) -> None:
    """A version is read as a checker reads a record (`INVALID_RECORD`): one that breaks a
    parse rule gives its code, and a commit that removes the record gives none."""
    (copied / ".astra" / "records" / "output2.csv.json").write_text("{")
    broken = commit(copied)
    (copied / ".astra" / "records" / "output2.csv.json").unlink()
    removed = commit(copied)
    versions = history(copied).timeline("output2")
    assert [v.commit for v in versions[:2]] == [removed, broken]
    assert versions[0].record is None
    assert isinstance(versions[1].record, tuple)
    assert [d.code for d in versions[1].record] == ["INVALID_SYNTAX"]
    assert versions[1].record[0].location.commit == broken
    assert len(versions) == 4


def test_a_record_never_committed_has_no_version(tmp_path: Path) -> None:
    top = repository(tmp_path, {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"})
    build(top)
    assert history(top).timeline("output2") == ()


def test_an_id_names_a_result(recorded: Recorded) -> None:
    """A result's id, not an output's: `output1` has results per universe, so its results'
    ids name a universe."""
    kept = history(recorded.top)
    for address in ("output1", "output3", "output1#u3", "decision1"):
        with pytest.raises(RequestError, match="is the address of no result"):
            kept.timeline(address)


TWO_STAGES = """\
spec_version: "0.1.0"
analyses:
  one: {path: one}
  two: {path: two}
universes:
  u1: {decisions: {one.d: a, two.d: a}}
"""
"""A top whose `one` and `two` each have a `fit` (`STAGE_FIT`), so that their results in `u1`
share the address `fit#u1` in their own folders."""

STAGE_FIT = """\
spec_version: "0.1.0"
decisions:
  d:
    options: {a: {}}
outputs:
  fit:
    type: metric
    format: json
    decisions: [d]
    recipe:
      command: python fit.py '{decisions.d}' '{output}'
"""


def test_a_bare_address_names_a_result_only_where_no_other_has_it(tmp_path: Path) -> None:
    """`one.fit#u1` is the id of `one`'s `fit` in `u1`, whose record is in `one`'s folder at the
    address `fit#u1`, which `two`'s `fit` has too: so that address names neither."""
    files = {"astra.yaml": TWO_STAGES, "one/astra.yaml": STAGE_FIT, "two/astra.yaml": STAGE_FIT}
    top = repository(tmp_path, files)
    build(top)
    first = commit(top)
    kept = history(top)
    (version,) = kept.timeline("one.fit#u1")
    assert (version.id, version.commit, version.place.address) == ("one.fit#u1", first, "fit#u1")
    assert version.place.record == "one/.astra/records/u1/fit.json.json"
    with pytest.raises(RequestError, match="`fit#u1` is the address of 2 results"):
        kept.timeline("fit#u1")


# --- lineage ---


def test_lineage_gives_the_versions_a_record_was_made_from(recorded: Recorded) -> None:
    """`output2`'s record at HEAD was made from the second versions of `output1#u1` and
    `output1#u2`, not `output1#u2`'s third, the latest; and each of those from
    `data/input1.csv`, a leaf, with its hash."""
    lineage = history(recorded.top).lineage("output2")
    assert lineage.version is not None and lineage.version.commit == recorded.second
    assert lineage.users == ()
    made_from = {link.entry: link for link in lineage.inputs}
    assert set(made_from) == {"output1#u1", "output1#u2"}
    for address, link in made_from.items():
        assert link.id == address  # the top's own result: its id is its address
        assert link.version is not None and link.version.commit == recorded.second
        assert link.digest == digest_bytes(f"{address} 2\n".encode())
        (below,) = link.inputs
        assert (below.entry, below.path, below.id) == ("input1", "data/input1.csv", None)
        assert below.digest == digest_bytes(b"2\n")


def test_lineage_where_no_version_has_the_hash_recorded(copied: Path) -> None:
    """A record that lists bytes no version of the result's record gives: the version is
    none, and nothing is below it."""
    remake(copied, "output1#u1", b"never committed\n")
    remake(copied, "output2", b"output2 3\n")
    git(copied, "add", ".astra/records/output2.csv.json")
    git(copied, "commit", "--quiet", "--message", "output2")
    lineage = history(copied).lineage("output2")
    made_from = {link.entry: link for link in lineage.inputs}
    assert (made_from["output1#u1"].version, made_from["output1#u1"].inputs) == (None, ())
    assert digest(record(made_from["output1#u2"].version)) == digest_bytes(b"output1#u2 3\n")


def test_lineage_never_gives_a_version_committed_after_the_record_that_lists_it(
    recorded: Recorded, copied: Path
) -> None:
    """A result made again that reproduces has the same `content_hash`. `output1#u2`, made
    again after `output2`'s record with its second version's bytes, gives the hash `output2`'s
    record lists, but `output2`'s recipe can't have read a later run: both ways, the version
    read is still the second."""
    remake(copied, "output1#u2", b"output1#u2 2\n")
    commit(copied)
    kept = history(copied)
    made_from = {link.entry: link for link in kept.lineage("output2").inputs}
    version = made_from["output1#u2"].version
    assert version is not None and version.commit == recorded.second
    (use,) = kept.lineage("output1#u2", used_by=True).users
    assert use.read is not None and use.read.commit == recorded.second


def test_lineage_used_by_gives_the_records_that_list_a_result(recorded: Recorded) -> None:
    """The other way: `output2`'s record at HEAD lists `output1#u2`, with the hash of its
    second version."""
    kept = history(recorded.top)
    lineage = kept.lineage("output1#u2", used_by=True)
    assert lineage.version is not None and lineage.version.commit == recorded.third
    assert lineage.inputs == ()
    (use,) = lineage.users
    assert (use.version.place.address, use.version.commit) == ("output2", recorded.second)
    assert (use.entry, use.digest) == ("output1#u2", digest_bytes(b"output1#u2 2\n"))
    assert use.read is not None and use.read.commit == recorded.second
    assert kept.lineage("output2", used_by=True).users == ()


# --- find ---


def test_find_by_hash_gives_the_versions_with_those_bytes(recorded: Recorded) -> None:
    kept = history(recorded.top)
    (found,) = kept.find(content_hash=digest_bytes(b"output1#u1\n").content_hash)
    assert (found.place.address, found.commit) == ("output1#u1", recorded.first)
    assert kept.find(content_hash=digest_bytes(b"made by no one\n").content_hash) == ()


def test_find_by_environment_gives_every_version_with_that_iri(recorded: Recorded) -> None:
    kept = history(recorded.top)
    found = kept.find(environment=ENVIRONMENT.iri)
    assert sorted((v.place.address, v.commit) for v in found) == sorted(
        [
            ("output1#u1", recorded.first),
            ("output1#u1", recorded.second),
            ("output1#u2", recorded.first),
            ("output1#u2", recorded.second),
            ("output2", recorded.first),
            ("output2", recorded.second),
        ]
    )
    (other,) = kept.find(environment=OTHER.iri)
    assert (other.place.address, other.commit) == ("output1#u2", recorded.third)


def test_find_takes_one_of_a_hash_and_an_environment(recorded: Recorded) -> None:
    kept = history(recorded.top)
    with pytest.raises(ValueError, match="exactly one"):
        kept.find(content_hash=digest_bytes(b"output1#u1\n").content_hash, environment=OTHER.iri)
    with pytest.raises(ValueError, match="exactly one"):
        kept.find()


# --- get ---


def test_get_gives_the_bytes_a_result_had_at_a_commit(recorded: Recorded) -> None:
    kept = history(recorded.top)
    assert kept.get("output1#u1", recorded.first) == b"output1#u1\n"
    assert kept.get("output1#u2", recorded.second) == b"output1#u2 2\n"
    assert kept.get("output1#u2", "HEAD") == b"output1#u2 3\n"


def test_get_where_the_commit_holds_no_record(recorded: Recorded) -> None:
    with pytest.raises(NotInHistoryError, match="holds no record at"):
        history(recorded.top).get("output1#u1", recorded.built_from)


def test_get_where_the_bytes_arent_in_git(copied: Path) -> None:
    """Results are often left out of git, and a record at a commit can be read whether or not
    the commit holds the bytes."""
    git(copied, "rm", "--quiet", "--cached", "results/output2.csv")
    git(copied, "commit", "--quiet", "--message", "results left out")
    left_out = head(copied)
    with pytest.raises(NotInHistoryError, match="aren't in git there"):
        history(copied).get("output2", left_out)


def test_get_where_the_bytes_arent_the_recorded_ones(copied: Path) -> None:
    (copied / "results" / "u1" / "output1.json").write_bytes(b"edited\n")
    edited = commit(copied)
    with pytest.raises(NotInHistoryError, match="aren't the ones its record there gives"):
        history(copied).get("output1#u1", edited)


def test_get_at_a_revision_that_names_no_commit(recorded: Recorded) -> None:
    with pytest.raises(RequestError, match="names no commit"):
        history(recorded.top).get("output1#u1", "nowhere")


# --- the stack it reads ---


def test_an_invalid_analysis_has_no_history(tmp_path: Path) -> None:
    """Like `resolve` and `check`, reading it raises `InvalidAnalysisError`."""
    top = repository(tmp_path, {"astra.yaml": MINIMAL.replace("type: metric", "type: plot")})
    with pytest.raises(api.InvalidAnalysisError):
        history(top)


def test_a_result_of_an_analysis_from_a_commit_has_its_one_version(tmp_path: Path) -> None:
    """Its records are read at the declared commit, which is its one version, and
    `get` reads at a revision of the repository that holds it. It is named by its id,
    `old.lib.once`, or by its address, `once`, which no other result has."""
    files = {
        "astra.yaml": FROM_COMMIT % ("lib: {path: lib}", "lib.once"),
        "lib/astra.yaml": TABLES,
        "lib/data/table.csv": "1\n",
    }
    top = repository(tmp_path, files)
    build(top)
    holding = commit(top)
    old = f"old: {{path: ., commit: '{holding}'}}"
    repository(top, {"astra.yaml": FROM_COMMIT % (old, "old.lib.once")})
    kept = history(top)
    (version,) = kept.timeline("once")
    assert kept.timeline("old.lib.once") == (version,)
    assert (version.commit, version.place.record) == (holding, "lib/.astra/records/once.json.json")
    assert record(version).address == "once"
    assert kept.get("once", holding) == b"once\n"


# --- astra history ---


def test_astra_history_timeline(recorded: Recorded) -> None:
    result = astra("history", "timeline", "output1#u2", str(recorded.top))
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "output1#u2  .astra/records/u2/output1.json.json"
    commits = [line.strip() for line in lines if line.startswith("  ") and line[2] != " "]
    assert commits == [recorded.third, recorded.second, recorded.first]
    third = digest_bytes(b"output1#u2 3\n").content_hash
    assert f"    bytes        {third}, 13 byte(s)" in lines
    assert f"    made at      {recorded.second}" in lines
    assert f"    environment  {OTHER.iri}" in lines
    assert lines[-1] == "3 version(s)"


def test_astra_history_timeline_exits_1_with_no_version_and_2_for_no_result(
    tmp_path: Path, recorded: Recorded
) -> None:
    top = repository(tmp_path, {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"})
    result = astra("history", "timeline", "output2", str(top))
    assert result.exit_code == 1
    assert "no record of `output2` is in HEAD's history" in result.stderr
    result = astra("history", "timeline", "output1", str(recorded.top))
    assert result.exit_code == 2
    assert "ADDR" in result.stderr


def test_astra_history_lineage(recorded: Recorded) -> None:
    result = astra("history", "lineage", "output2", str(recorded.top))
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:2] == ["output2  .astra/records/output2.csv.json", f"  {recorded.second}"]
    at = lines.index("made from")
    u1, input1 = (digest_bytes(data).content_hash for data in (b"output1#u1 2\n", b"2\n"))
    assert lines[at + 1 : at + 5] == [
        f"  output1#u1: {u1}, 13 byte(s)",
        f"    output1#u1's record of {recorded.second}, made at {recorded.first}",
        f"    input1: {input1}, 2 byte(s)",
        "      the file data/input1.csv",
    ]


def test_astra_history_lineage_used_by(recorded: Recorded) -> None:
    result = astra("history", "lineage", "output1#u2", str(recorded.top), "--used-by")
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    at = lines.index("used by")
    assert lines[at + 1].startswith(
        f"  output2, its record of {recorded.second}, through `output1#u2`: "
    )
    read = f"    output1#u2's record of {recorded.second}, made at {recorded.first}"
    assert lines[at + 2] == read


def test_astra_history_shows_each_result_by_its_id(tmp_path: Path) -> None:
    """A result is shown by its id, as `astra status` lists it: its address is its record's,
    `once` for `lib.once` and `fit#u1` for both `one.fit#u1` and `two.fit#u1`, so an address
    shown could name another result, or none, where it is given back as ADDR."""
    files = {
        "astra.yaml": FROM_COMMIT % ("lib: {path: lib}", "lib.once"),
        "lib/astra.yaml": TABLES,
        "lib/data/table.csv": "1\n",
    }
    top = repository(tmp_path / "reads", files)
    built = head(top)
    build(top)
    kept = commit(top)
    lines = astra("history", "lineage", "result", str(top)).stdout.splitlines()
    assert f"    lib.once's record of {kept}, made at {built}" in lines
    lines = astra("history", "lineage", "lib.once", str(top), "--used-by").stdout.splitlines()
    assert lines[0] == "lib.once  lib/.astra/records/once.json.json"
    at = lines.index("used by")
    assert lines[at + 1].startswith(f"  result, its record of {kept}, through `lib.once`: ")
    assert lines[at + 2] == f"    lib.once's record of {kept}, made at {built}"
    files = {"astra.yaml": TWO_STAGES, "one/astra.yaml": STAGE_FIT, "two/astra.yaml": STAGE_FIT}
    top = repository(tmp_path / "stages", files)
    build(top)
    commit(top)
    found = astra("history", "find", str(top), "--environment", ENVIRONMENT.iri)
    assert [line for line in found.stdout.splitlines() if not line.startswith(" ")] == [
        "one.fit#u1  one/.astra/records/u1/fit.json.json",
        "two.fit#u1  two/.astra/records/u1/fit.json.json",
        "2 version(s)",
    ]
    for id_ in ("one.fit#u1", "two.fit#u1"):
        shown = astra("history", "timeline", id_, str(top))
        assert shown.stdout.splitlines()[0].startswith(f"{id_}  ")


def test_astra_history_lineage_of_a_record_that_isnt_valid_exits_1(copied: Path) -> None:
    (copied / ".astra" / "records" / "output2.csv.json").write_text("{")
    commit(copied)
    result = astra("history", "lineage", "output2", str(copied))
    assert result.exit_code == 1
    assert "error INVALID_SYNTAX" in result.stdout


def test_astra_history_find(recorded: Recorded) -> None:
    old = digest_bytes(b"output1#u1\n").content_hash
    result = astra("history", "find", str(recorded.top), "--hash", old)
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:2] == ["output1#u1  .astra/records/u1/output1.json.json", f"  {recorded.first}"]
    assert lines[-1] == "1 version(s)"
    result = astra("history", "find", str(recorded.top), "--environment", ENVIRONMENT.iri)
    assert (result.exit_code, result.stdout.splitlines()[-1]) == (0, "6 version(s)")
    result = astra("history", "find", str(recorded.top), "--environment", "urn:example:none")
    assert result.exit_code == 1
    assert "no version of a result's record has urn:example:none" in result.stderr
    assert astra("history", "find", str(recorded.top)).exit_code == 2
    both = ("--hash", old, "--environment", ENVIRONMENT.iri)
    assert astra("history", "find", str(recorded.top), *both).exit_code == 2


def test_astra_history_get(recorded: Recorded) -> None:
    result = astra("history", "get", f"output1#u1@{recorded.first}", str(recorded.top))
    assert result.exit_code == 0, result.stderr
    assert result.stdout_bytes == b"output1#u1\n"
    result = astra("history", "get", f"output1#u1@{recorded.built_from}", str(recorded.top))
    assert (result.exit_code, result.stdout_bytes) == (1, b"")
    assert f"astra: {recorded.built_from} holds no record at" in result.stderr
    for asked in ("output1#u1@nowhere", "output1#u1", "nothing@HEAD", "@HEAD"):
        result = astra("history", "get", asked, str(recorded.top))
        assert result.exit_code == 2, asked
        assert "ADDR@REV" in result.stderr


def test_astra_history_of_an_invalid_analysis_shows_why_and_exits_1(tmp_path: Path) -> None:
    top = repository(tmp_path, {"astra.yaml": MINIMAL.replace("type: metric", "type: plot")})
    result = astra("history", "timeline", "result", str(top))
    assert result.exit_code == 1
    assert "astra.yaml: invalid, 1 error(s), 0 warning(s)" in result.stdout


def test_astra_history_exits_2_where_there_is_no_analysis(tmp_path: Path) -> None:
    result = astra("history", "timeline", "output2", str(tmp_path / "nothere"))
    assert result.exit_code == 2
