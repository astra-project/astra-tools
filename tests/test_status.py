"""The checker: the status of each result in scope, by the check rules, and the evidence's;
what a result that isn't unchanged breaks itself (`Status.why`) and which of its entries read a
result that isn't what it was made from (`Status.stale_inputs`), which is all a runner goes by;
`api.status`, its report as JSON, and `astra status`.

The stacks are the worked example, built as a runner builds it (`conftest.build`); an `inner`
below a `stage`, each result kept in the folder of the analysis that declares its output, and
read by a folder's name and by an alias; an analysis from a commit, read through its records,
one a declaration names, one recorded before results were kept so, and a submodule's; and
astra-spec's record fixtures, at a result's place. At the end, every check code of rules.json
has a case that breaks it, and each edit of the worked example in `EDITS`, its records
committed, gives the effects it lists.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from astra import api
from astra._internal.documents.catalogue import Catalogue
from astra._internal.results.hashing import Digest, digest_bytes
from astra._internal.results.status import CODES
from astra.cli import main
from astra.model.status_report import Status, StatusReport
from tests.conftest import ENVIRONMENT, MINIMAL, RUNNER, build, git, head, remake, repository
from tests.spec import DOCUMENTS
from tests.test_validate import WORKED_EXAMPLE


def astra(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


def statuses(report: StatusReport) -> dict[str, tuple[str, str | None]]:
    """Each result's id, and its record's and bytes' statuses."""
    return {
        id_: (status.state, status.bytes.state if status.bytes else None)
        for id_, status in report.statuses.items()
    }


def codes(report: StatusReport, id_: str) -> list[str]:
    """The codes of the rules the result `id_` itself breaks."""
    return [broken.code for broken in report.statuses[id_].why]


def messages(report: StatusReport, id_: str) -> list[str]:
    return [broken.message for broken in report.statuses[id_].why]


def errors(status: Status) -> list[str]:
    """The codes of the `MUST`s a result itself breaks: a result that is stale with none is
    stale only through what it reads."""
    return [broken.code for broken in status.why if broken.level == "error"]


def recorded(status: Status) -> dict[str, Digest]:
    """What a result's record says its recipe read, by entry."""
    assert status.record is not None
    return {
        item.entry: Digest(item.content_hash, item.size)
        for item in status.record.generated_by.inputs
    }


def cited(
    resolved: api.ResolvedAnalysis, report: StatusReport
) -> list[tuple[str, int, tuple[str, ...] | None, str]]:
    """Each evidence with a status: the insight it backs, which item of its `evidence`, the
    results it cites, as the resolved analysis gives them, and its status."""
    insights = {
        insight.ref: insight
        for analysis in resolved.analyses
        for insight in (*analysis.prior_insights, *analysis.findings)
    }
    return [
        (each.insight, each.index, insights[each.insight].evidence[each.index].cites, each.state)
        for each in report.evidence
    ]


def rewrite(path: Path, change: Callable[[dict[str, Any]], object]) -> None:
    """Change the JSON value of the record at `path` in place."""
    value = json.loads(path.read_text("utf-8"))
    change(value)
    path.write_text(json.dumps(value), "utf-8")


UNCHANGED = {
    "output1#u1": ("unchanged", "present"),
    "output1#u2": ("unchanged", "present"),
    "output2": ("unchanged", "present"),
}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The worked example, committed with its input, and built from that commit."""
    files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"}
    top = repository(tmp_path_factory.mktemp("worked"), files)
    build(top)
    return top


@pytest.fixture
def worked(built: Path, tmp_path: Path) -> Path:
    """A copy of `built` of the test's own."""
    return Path(shutil.copytree(built, tmp_path / "worked", symlinks=True))


# --- the worked example: every rule kept, and MISSING_RECORD ---


def test_a_built_analysis_is_unchanged_and_present(worked: Path) -> None:
    """A result for which every rule holds is `unchanged` and `present`, and so is the evidence
    that cites it. A checker reads records only through the results in scope, so a record of
    nothing in scope isn't read."""
    (worked / ".astra" / "records" / "output3.json").write_text("not a record")
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    assert all(status.why == () for status in report.statuses.values())
    assert all(status.stale_inputs == () for status in report.statuses.values())
    assert cited(api.resolve(worked), report) == [
        ("findings.insight1", 0, ("output2",), "unchanged")
    ]
    assert report.evidence[0].why == ()
    # The report holds a status for each result `resolve` gives, by id and in their order, and
    # none of the analysis: both give the commit they were read at, to tell they agree.
    resolved = api.resolve(worked)
    assert list(report.statuses) == [result.id for result in resolved.results]
    assert report.head == resolved.head == git(worked, "rev-parse", "HEAD").strip()
    # Each status holds the record at its result's place.
    for id_, status in report.statuses.items():
        assert status.record is not None and status.record.address == id_
        assert status.record.generated_by.environment == ENVIRONMENT


def test_a_result_with_no_record_is_missing(tmp_path: Path) -> None:
    """MISSING_RECORD: a result built nowhere is `missing`, with no recorded bytes (`absent`), and
    neither INVALID_RECORD, MISPLACED_RECORD nor MISSING_RECORD_INPUTS is checked for it, nor
    ABSENT_RESULT, for a result that is `missing`. Its status holds no record."""
    files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"}
    report = api.status(repository(tmp_path, files))
    assert statuses(report) == {id_: ("missing", "absent") for id_ in UNCHANGED}
    assert codes(report, "output2") == ["MISSING_RECORD"]
    assert report.statuses["output2"].record is None
    # A result that is missing itself says nothing of what it reads.
    assert report.statuses["output2"].stale_inputs == ()


def test_a_record_missing_at_its_place_makes_that_result_missing(worked: Path) -> None:
    """MISSING_RECORD, at `.astra/records/{universe}/{id}.json`; and a result made from it has
    a valid record, but not what it was made from, so it is stale: through the entry that reads
    it, and by no rule it breaks itself."""
    (worked / ".astra" / "records" / "u2" / "output1.json").unlink()
    report = api.status(worked)
    assert statuses(report)["output1#u2"] == ("missing", "absent")
    assert codes(report, "output1#u2") == ["MISSING_RECORD"]
    (broken,) = report.statuses["output1#u2"].why
    assert (broken.level, broken.location.file) == ("error", ".astra/records/u2/output1.json")
    assert statuses(report)["output2"] == ("stale", "present")
    assert report.statuses["output2"].why == ()
    assert report.statuses["output2"].stale_inputs == ("output1#u2",)


# --- INVALID_RECORD, and astra-spec's record fixtures ---


INVALID = sorted((DOCUMENTS / "invalid").glob("ProvenanceRecord-*.json"))
VALID = sorted((DOCUMENTS / "valid").glob("ProvenanceRecord-*.json"))


def header(fixture: Path) -> str:
    """The code a fixture's `.header` sidecar names, as `# rule: CODE`."""
    text = fixture.with_suffix(".header").read_text("utf-8")
    return next(line.split(":", 1)[1].strip() for line in text.splitlines() if "rule:" in line)


@pytest.mark.parametrize("fixture", INVALID, ids=lambda path: path.stem)
def test_an_invalid_record_fixture_leaves_its_result_missing(worked: Path, fixture: Path) -> None:
    """A record that breaks a parse or schema rule leaves its result `missing`, under
    INVALID_RECORD, whose message ends with the code it breaks, and isn't checked by
    MISPLACED_RECORD or MISSING_RECORD_INPUTS, nor its bytes by ABSENT_RESULT."""
    shutil.copy(fixture, worked / ".astra" / "records" / "output2.json")
    found = api.status(worked).statuses["output2"]
    assert (found.state, found.bytes, found.record) == ("missing", api.Bytes("absent"), None)
    assert {(broken.code, broken.level) for broken in found.why} == {("INVALID_RECORD", "error")}
    assert all(broken.message.endswith(f" ({header(fixture)})") for broken in found.why)
    assert all(broken.location.file == ".astra/records/output2.json" for broken in found.why)


@pytest.mark.parametrize("fixture", VALID, ids=lambda path: path.stem)
def test_a_valid_record_fixture_breaks_no_parse_or_schema_rule(worked: Path, fixture: Path) -> None:
    """Read at a result's place, it is judged by the other rules: its address and commit
    are another result's, so the result is still missing, but not by INVALID_RECORD."""
    shutil.copy(fixture, worked / ".astra" / "records" / "output2.json")
    found = codes(api.status(worked), "output2")
    assert "INVALID_RECORD" not in found
    assert "MISPLACED_RECORD" in found


def test_a_record_of_a_later_minor_version_is_read_by_the_open_schema(worked: Path) -> None:
    """A field it doesn't know is ignored in a record of a greater minor version, and is
    UNKNOWN_FIELD in one of 0.1; a record below 0.1 has no schema, which is INVALID_RECORD
    itself, so its message names no other code."""
    path = worked / ".astra" / "records" / "output2.json"
    rewrite(path, lambda value: value.update(spec_version="0.2.0", later=1))
    report = api.status(worked)
    assert statuses(report)["output2"] == ("unchanged", "present")
    record = report.statuses["output2"].record
    assert record is not None and record.spec_version == "0.2.0"
    rewrite(path, lambda value: value.update(spec_version="0.1.3"))
    first = api.status(worked).statuses["output2"].why[0]
    assert (first.code, first.location.key) == ("INVALID_RECORD", "later")
    assert first.message.endswith(" (UNKNOWN_FIELD)")
    rewrite(path, lambda value: value.update(spec_version="0.0.9"))
    first = api.status(worked).statuses["output2"].why[0]
    assert (first.code, first.location.pointer) == ("INVALID_RECORD", "/spec_version")
    assert first.message == "records begin at 0.1.0: 0.0.9 has no schema"


# --- MISPLACED_RECORD and MISSING_RECORD_INPUTS ---


def test_a_record_of_another_result_is_misplaced(worked: Path) -> None:
    """MISPLACED_RECORD: a record is the record only of the result its `address` names, so the
    status of the result whose place it is at holds none."""
    records = worked / ".astra" / "records"
    shutil.copy(records / "u1" / "output1.json", records / "u2" / "output1.json")
    report = api.status(worked)
    assert statuses(report)["output1#u2"] == ("missing", "absent")
    assert codes(report, "output1#u2") == ["MISPLACED_RECORD"]
    assert report.statuses["output1#u2"].record is None
    assert report.statuses["output2"].stale_inputs == ("output1#u2",)


def test_a_record_holds_one_item_for_each_entry_its_output_lists(worked: Path) -> None:
    """MISSING_RECORD_INPUTS: exactly one item for each entry its output lists at the record's
    commit, matched by `entry`, and no other item."""
    path = worked / ".astra" / "records" / "output2.json"
    original = json.loads(path.read_text("utf-8"))
    items = original["generated_by"]["inputs"]

    def check(new: list[dict[str, Any]]) -> tuple[str, list[str]]:
        rewrite(path, lambda value: value["generated_by"].update(inputs=new))
        report = api.status(worked)
        return statuses(report)["output2"][0], codes(report, "output2")

    assert check(items[::-1]) == ("unchanged", [])  # their order carries no meaning
    assert check(items[:1]) == ("missing", ["MISSING_RECORD_INPUTS"])
    assert check([*items, items[0]]) == ("missing", ["MISSING_RECORD_INPUTS"])
    extra = {**items[0], "entry": "input1"}
    assert check([*items, extra]) == ("missing", ["MISSING_RECORD_INPUTS"])


def test_a_record_of_an_output_that_lists_no_inputs_has_none(tmp_path: Path) -> None:
    """A record of an output that lists no inputs gives none, and can leave `inputs` out."""
    top = repository(tmp_path, {"astra.yaml": MINIMAL})
    build(top)
    path = top / ".astra" / "records" / "result.json"
    assert json.loads(path.read_text("utf-8"))["generated_by"]["inputs"] == []
    assert statuses(api.status(top)) == {"result": ("unchanged", "present")}
    rewrite(path, lambda value: value["generated_by"].pop("inputs"))
    report = api.status(top)
    assert statuses(report) == {"result": ("unchanged", "present")}
    record = report.statuses["result"].record
    assert record is not None and record.generated_by.inputs == ()


def test_a_record_whose_commit_cant_be_read_makes_its_result_stale(worked: Path) -> None:
    """A valid record naming a commit the repository hasn't makes its result
    `stale`, with that as its reason; and so does one naming a commit at which its output
    isn't there. Its bytes are still compared with the record's, which its status holds."""
    path = worked / ".astra" / "records" / "output2.json"
    rewrite(path, lambda value: value["generated_by"].update(commit="0" * 40))
    report = api.status(worked)
    assert statuses(report)["output2"] == ("stale", "present")
    assert codes(report, "output2") == ["STALE_RESULT"]
    assert "0" * 40 in messages(report, "output2")[0]
    found = report.statuses["output2"]
    assert found.record is not None and found.record.generated_by.commit == "0" * 40
    assert found.stale_inputs == ()  # nothing it reads is compared with what that commit gives
    (worked / "astra.yaml").write_text(MINIMAL)
    git(worked, "commit", "--quiet", "--all", "--message", "minimal")
    before = git(worked, "rev-parse", "HEAD").strip()
    (worked / "astra.yaml").write_text(WORKED_EXAMPLE)
    rewrite(path, lambda value: value["generated_by"].update(commit=before))
    report = api.status(worked)
    assert statuses(report)["output2"] == ("stale", "present")
    assert codes(report, "output2") == ["STALE_RESULT"]
    assert "astra.yaml declares no output `output2`" in messages(report, "output2")[0]


# --- STALE_RESULT: when a result is unchanged ---


def test_editing_a_description_or_a_label_changes_nothing(worked: Path) -> None:
    """Editing a description leaves a result unchanged, and so does a label: STALE_RESULT
    compares neither. A finding reworded is in `EDITS`."""
    text = WORKED_EXAMPLE.replace(
        "    type: table\n", "    type: table\n    description: The comparison.\n"
    )
    (worked / "astra.yaml").write_text(text.replace("label: Example", "label: An example"))
    assert statuses(api.status(worked)) == UNCHANGED


@pytest.mark.parametrize(
    "old, new, what",
    [
        ("python src/output1.py", "python3 src/output1.py", "its recipe's command"),
        ("format: json", "format: csv", "its format is `csv`, where it was `json`"),
    ],
)
def test_a_change_to_the_outputs_declaration_makes_it_stale(
    worked: Path, old: str, new: str, what: str
) -> None:
    """STALE_RESULT: its recipe's command, and its format, the extension of its default place
    so that its bytes are absent there too; and `output2`, which reads it, is stale. The first
    breaks the rule itself, at its record; the second only reads results that aren't unchanged,
    by the entries that read them."""
    (worked / "astra.yaml").write_text(WORKED_EXAMPLE.replace(old, new, 1))
    report = api.status(worked)
    assert statuses(report)["output1#u1"][0] == "stale"
    first = report.statuses["output1#u1"].why[0]
    assert (first.code, first.level) == ("STALE_RESULT", "error")
    assert first.message.startswith(what)
    assert first.location.file == ".astra/records/u1/output1.json"
    assert report.statuses["output1#u1"].stale_inputs == ()
    assert statuses(report)["output2"][0] == "stale"
    assert errors(report.statuses["output2"]) == []
    assert report.statuses["output2"].stale_inputs == ("output1#u1", "output1#u2")


def test_the_order_of_inputs_counts_and_that_of_decisions_doesnt(tmp_path: Path) -> None:
    """Results *made from*: its inputs and their order (`{inputs}` passes them in that order),
    and its decisions, in any order (each reaches the recipe by name)."""
    text = WORKED_EXAMPLE.replace(
        "    options:\n      a: {}\n      b: {}\n",
        "    options:\n      a: {}\n      b: {}\n  decision2:\n    options: {c: {}}\n",
    ).replace("decisions: [decision1]", "decisions: [decision1, decision2]")
    text = text.replace("{decision1: a}", "{decision1: a, decision2: c}").replace(
        "{decision1: b}", "{decision1: b, decision2: c}"
    )
    top = repository(tmp_path, {"astra.yaml": text, "data/input1.csv": "1\n"})
    build(top)
    (top / "astra.yaml").write_text(
        text.replace("[decision1, decision2]", "[decision2, decision1]")
    )
    report = api.status(top)
    assert {s[0] for s in statuses(report).values()} == {"unchanged"}
    (top / "astra.yaml").write_text(
        text.replace("[output1#u1, output1#u2]", "[output1#u2, output1#u1]")
    )
    report = api.status(top)
    assert statuses(report)["output2"][0] == "stale"
    assert messages(report, "output2") == [
        "its inputs are [`output1#u2`, `output1#u1`], in that order, where they were "
        f"[`output1#u1`, `output1#u2`] at {git(top, 'rev-parse', 'HEAD').strip()[:12]}"
    ]
    # What it reads is unchanged, each by its entry, in whatever order.
    assert report.statuses["output2"].stale_inputs == ()


def test_a_result_made_again_with_other_bytes_makes_its_readers_stale(worked: Path) -> None:
    """The script `output1`'s recipe runs is edited, and all three stay unchanged;
    once `output1` in `u1` is made again with other bytes, it is unchanged itself, and `output2`
    is stale through the entry that reads it, by no rule of its own: its record gives the bytes
    it read, which aren't the ones `output1`'s record now gives. It stays so until it is
    rebuilt, and is unchanged again where the rebuilt bytes are the same."""
    (worked / "src").mkdir()
    (worked / "src" / "output1.py").write_text("print('edited')\n")
    git(worked, "add", "src")
    git(worked, "commit", "--quiet", "--message", "the script is edited")
    assert statuses(api.status(worked)) == UNCHANGED
    remake(worked, "output1#u1", b"output1#u1\n")  # the same bytes
    assert statuses(api.status(worked)) == UNCHANGED
    remake(worked, "output1#u1", b"other\n")
    report = api.status(worked)
    assert statuses(report)["output1#u1"] == ("unchanged", "present")
    compared = report.statuses["output2"]
    assert (compared.state, compared.bytes, compared.why) == ("stale", api.Bytes("present"), ())
    assert compared.stale_inputs == ("output1#u1",)
    assert recorded(compared)["output1#u1"] == digest_bytes(b"output1#u1\n")
    remade = report.statuses["output1#u1"].record
    assert remade is not None and remade.content_hash == digest_bytes(b"other\n").content_hash
    remake(worked, "output2", b"output2\n")
    assert statuses(api.status(worked)) == UNCHANGED


# --- What a runner goes by, once it has rebuilt what a result reads ---


def test_a_result_stale_only_through_what_it_reads_breaks_no_rule_itself(worked: Path) -> None:
    """Results *made from*: a result made from a stale one is stale only until that one is
    rebuilt with the hash it recorded. `output1`'s command changes, so both its results break
    STALE_RESULT themselves, and read nothing that isn't unchanged; `output2` is stale only
    through them: no error in its `why`, both entries in `stale_inputs`, and its record still
    there, giving for each entry the bytes its recipe read. A runner that rebuilds both needs
    nothing else, and no second check, to tell whether `output2` is unchanged again: it is
    where each was rebuilt with the hash the record gives for its entry."""
    text = WORKED_EXAMPLE.replace("python src/output1.py", "python3 src/output1.py", 1)
    (worked / "astra.yaml").write_text(text)
    report = api.status(worked)
    for id_ in ("output1#u1", "output1#u2"):
        own = report.statuses[id_]
        assert (own.state, errors(own), own.stale_inputs) == ("stale", ["STALE_RESULT"], ())
    compared = report.statuses["output2"]
    assert (compared.state, compared.why) == ("stale", ())
    assert compared.stale_inputs == ("output1#u1", "output1#u2")
    assert recorded(compared) == {
        "output1#u1": digest_bytes(b"output1#u1\n"),
        "output1#u2": digest_bytes(b"output1#u2\n"),
    }


def test_a_result_stale_in_itself_and_through_what_it_reads_says_both(worked: Path) -> None:
    """`output2`'s own command changes, and so does the content of the input both results of
    `output1` read: `output2` breaks STALE_RESULT itself, and reads two results that aren't
    unchanged. The error in its `why` says that rebuilding those with the bytes it read
    wouldn't leave it unchanged."""
    text = WORKED_EXAMPLE.replace("python src/output2.py", "python3 src/output2.py", 1)
    (worked / "astra.yaml").write_text(text)
    (worked / "data" / "input1.csv").write_text("2\n")
    compared = api.status(worked).statuses["output2"]
    assert (compared.state, errors(compared)) == ("stale", ["STALE_RESULT"])
    assert compared.stale_inputs == ("output1#u1", "output1#u2")


LFS = f"version https://git-lfs.github.com/spec/v1\noid sha256:{'a' * 64}\nsize 6\n"

STANDING_IN = MINIMAL.replace("    format: json\n", "    format: json\n    inputs: [input1]\n") + (
    "inputs:\n  input1: {path: data/input1.bin}\n"
)


def test_an_inputs_content_is_never_what_stands_in_for_it(tmp_path: Path) -> None:
    """STALE_RESULT compares the content of its inputs, never what stands in for it: a
    Git LFS pointer gives its content's hash and size, and the record of what the
    recipe read holds those, not the pointer's own. An input whose content changed is the
    result's own change, not a stale input: only an entry that reads a result is one."""
    top = repository(tmp_path, {"astra.yaml": STANDING_IN, "data/input1.bin": LFS})
    build(top)  # it hashes the pointer, as no runner would
    report = api.status(top)
    assert statuses(report) == {"result": ("stale", "present")}
    assert codes(report, "result") == ["STALE_RESULT"]
    assert messages(report, "result") == [
        "the content of `input1`, data/input1.bin, isn't what the recipe read"
    ]
    assert report.statuses["result"].stale_inputs == ()
    path = top / ".astra" / "records" / "result.json"
    content = {"entry": "input1", "content_hash": f"sha256:{'a' * 64}", "size": 6}
    rewrite(path, lambda value: value["generated_by"].update(inputs=[content]))
    assert statuses(api.status(top)) == {"result": ("unchanged", "present")}


# --- ABSENT_RESULT ---


def test_bytes_that_arent_the_recorded_ones_are_absent(worked: Path) -> None:
    """ABSENT_RESULT, a SHOULD: other bytes, a stand-in or nothing at the default place are
    `absent`, which leaves the record `unchanged` and the check passing. It is a warning in the
    result's `why`, so no error there, and the status still holds the record: its own bytes
    being absent is no change of what a result is made from."""
    (worked / "results" / "output2.csv").write_text("other\n")
    report = api.status(worked)
    assert statuses(report)["output2"] == ("unchanged", "absent")
    (broken,) = [broken for status in report.statuses.values() for broken in status.why]
    assert (broken.code, broken.level, broken.location.file) == (
        "ABSENT_RESULT",
        "warning",
        "results/output2.csv",
    )
    assert broken.message == "the bytes at results/output2.csv aren't the ones its record gives"
    found = report.statuses["output2"]
    assert (errors(found), found.stale_inputs) == ([], ())
    assert found.record is not None and found.record.address == "output2"
    assert astra("status", str(worked)).exit_code == 0
    (worked / "results" / "output2.csv").write_text(LFS)
    assert statuses(api.status(worked))["output2"] == ("unchanged", "absent")
    (worked / "results" / "output2.csv").unlink()
    report = api.status(worked)
    assert statuses(report)["output2"] == ("unchanged", "absent")
    assert messages(report, "output2") == [
        "no file is at results/output2.csv, the result's default place"
    ]


# --- STALE_EVIDENCE ---


def test_evidence_gets_the_status_of_the_results_it_cites(worked: Path) -> None:
    """STALE_EVIDENCE: an `artifact` pinned names one result; one naming an output built per
    universe without a pin cites its results in each of the root's universes, and gets the
    worst of their statuses, `missing` then `stale`."""
    text = WORKED_EXAMPLE.replace(
        "      - artifact: output2\n",
        "      - artifact: output2\n      - artifact: output1#u2\n      - artifact: output1\n",
    )
    (worked / "astra.yaml").write_text(text)
    report = api.status(worked)
    assert cited(api.resolve(worked), report) == [
        ("findings.insight1", 0, ("output2",), "unchanged"),
        ("findings.insight1", 1, ("output1#u2",), "unchanged"),
        ("findings.insight1", 2, ("output1#u1", "output1#u2"), "unchanged"),
    ]
    assert all(evidence.why == () for evidence in report.evidence)
    (worked / "astra.yaml").write_text(text.replace("{decision1: a}", "{decision1: b}"))
    report = api.status(worked)
    assert [e.state for e in report.evidence] == ["stale", "unchanged", "stale"]
    (worked / ".astra" / "records" / "u2" / "output1.json").unlink()
    report = api.status(worked)
    assert [e.state for e in report.evidence] == ["stale", "missing", "missing"]
    evidence = report.evidence[2]
    assert [(d.code, d.level, d.location.pointer) for d in evidence.why] == [
        ("STALE_EVIDENCE", "error", "/findings/insight1/evidence/2/artifact")
    ]
    assert evidence.why[0].message == (
        "the evidence cites `output1#u1`, `output1#u2`: one of them is missing"
    )


LONE = """\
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
"""An analysis whose `out`, listing its decision `d`, is built per universe."""

UNBUILT = MINIMAL + (
    """\
findings:
  insight1:
    claim: lib's out is cited.
    evidence:
      - artifact: lib.out
"""
)
"""A root with no universes, whose evidence cites `lib`'s `out`, built per universe, without a
pin."""


def test_evidence_that_cites_no_result_is_missing_and_fails_the_check(tmp_path: Path) -> None:
    """An `artifact` naming an output built per universe without a pin cites its results in
    each of the root's universes, here none, as the root has none, and if there are none, it is
    `missing`; `astra status` exits 1, though every result in scope is unchanged."""
    top = repository(tmp_path, {"astra.yaml": UNBUILT, "lib/astra.yaml": LONE})
    build(top)
    report = api.status(top)
    assert statuses(report) == {"result": ("unchanged", "present")}
    assert cited(api.resolve(top), report) == [("findings.insight1", 0, (), "missing")]
    assert [d.code for d in report.evidence[0].why] == ["STALE_EVIDENCE"]
    assert "cites no result" in report.evidence[0].why[0].message
    assert astra("status", str(top)).exit_code == 1


# --- A sub-analysis's results: in its own folder, whatever address reads them ---


STAGES = """\
spec_version: "0.1.0"
analyses:
  inner: {path: stage/inner}
outputs:
  through_alias:
    type: metric
    format: json
    inputs: [inner.output1]
    recipe:
      command: python make.py '{inputs.inner.output1}' '{output}'
  through_folders:
    type: metric
    format: json
    inputs: [stage.inner.output1]
    recipe:
      command: python make.py '{inputs.stage.inner.output1}' '{output}'
  through_staged:
    type: metric
    format: json
    inputs: [stage.staged]
    recipe:
      command: python make.py '{inputs.stage.staged}' '{output}'
universes:
  u1: {decisions: {inner.decision1: a}}
  u2: {decisions: {stage.inner.decision1: b}}
findings:
  insight1:
    claim: Both addresses reach one result.
    evidence:
      - artifact: inner.output1#u1
      - artifact: stage.inner.output1#u1
"""
"""A root that reads `output1` of `stage/inner` by its folders' names and by the alias `inner`,
and selects its decision by each; `stage`'s `staged` reads it too, by its folder's name. Its
evidence cites it by both addresses."""

STAGE = """\
spec_version: "0.1.0"
outputs:
  staged:
    type: metric
    format: json
    inputs: [inner.output1]
    recipe:
      command: python make.py '{inputs.inner.output1}' '{output}'
"""

INNER = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  output1:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
"""

STAGED = {
    f"{address}#{universe}": ("unchanged", "present")
    for address in (
        "stage.inner.output1",
        "stage.staged",
        "through_alias",
        "through_folders",
        "through_staged",
    )
    for universe in ("u1", "u2")
}
"""The results in scope of `STAGES`, built: each by its id, its address from the root."""


@pytest.fixture
def stages(tmp_path: Path) -> Path:
    """`STAGES`, with `stage` and `stage/inner`, committed and built from the root."""
    files = {"astra.yaml": STAGES, "stage/astra.yaml": STAGE, "stage/inner/astra.yaml": INNER}
    top = repository(tmp_path, files)
    build(top)
    return top


def records(top: Path) -> list[str]:
    """Each record in the working tree `top`, as a path from it."""
    return sorted(
        path.relative_to(top).as_posix() for path in top.glob("**/.astra/records/**/*.json")
    )


def test_a_sub_analysiss_result_is_recorded_and_checked_in_its_own_folder(stages: Path) -> None:
    """Results *place*: a result is kept in the folder of the analysis that declares its
    output, under the output's id, and its record names it by that id and its universe's, not by
    an address from the root. Read by a folder's name and by an alias, `output1` of `stage/inner`
    has one result in each universe, with one record, one status and one id."""
    report = api.status(stages)
    assert statuses(report) == STAGED
    assert all(status.why == () for status in report.statuses.values())
    assert records(stages) == sorted(
        f"{folder}.astra/records/{universe}/{id_}.json"
        for universe in ("u1", "u2")
        for folder, id_ in (
            ("", "through_alias"),
            ("", "through_folders"),
            ("", "through_staged"),
            ("stage/", "staged"),
            ("stage/inner/", "output1"),
        )
    )
    assert (stages / "stage" / "inner" / "results" / "u1" / "output1.json").is_file()
    assert not (stages / "results" / "u1" / "stage.inner.output1.json").exists()
    found = report.statuses["stage.inner.output1#u1"].record
    assert found is not None and found.address == "output1#u1"
    found = report.statuses["stage.staged#u2"].record
    assert found is not None and found.address == "staged#u2"
    # What reads it lists it as its own file writes the entry, whichever address that is.
    assert set(recorded(report.statuses["through_alias#u1"])) == {"inner.output1"}
    assert set(recorded(report.statuses["through_folders#u1"])) == {"stage.inner.output1"}
    assert set(recorded(report.statuses["stage.staged#u1"])) == {"inner.output1"}
    shown = astra("status", str(stages))
    assert shown.exit_code == 0, shown.output
    assert (
        "stage.inner.output1#u1  unchanged  present  stage/inner/.astra/records/u1/output1.json"
        in shown.stdout.splitlines()
    )


def test_a_record_at_the_root_under_an_address_isnt_a_sub_analysiss(stages: Path) -> None:
    """MISSING_RECORD: the record of a sub-analysis's result is looked for in its folder. One
    kept at the root of the repository under the result's address from there, as before results
    were kept with their outputs, is no record of it in the working tree, nor are the bytes
    beside it its bytes. Whatever reads the result reads one that isn't unchanged, by whichever
    address."""
    inner, root = stages / "stage" / "inner", stages
    for name in ("stage.inner.output1", "inner.output1"):
        place = root / ".astra" / "records" / "u1" / f"{name}.json"
        shutil.copy(inner / ".astra" / "records" / "u1" / "output1.json", place)
        rewrite(place, lambda value, name=name: value.update(address=f"{name}#u1"))
        shutil.copy(
            inner / "results" / "u1" / "output1.json", root / "results" / "u1" / f"{name}.json"
        )
    (inner / ".astra" / "records" / "u1" / "output1.json").unlink()
    (inner / "results" / "u1" / "output1.json").unlink()
    report = api.status(stages)
    missing = report.statuses["stage.inner.output1#u1"]
    assert (missing.state, missing.bytes, missing.record) == ("missing", api.Bytes("absent"), None)
    assert [(d.code, d.location.file) for d in missing.why] == [
        ("MISSING_RECORD", "stage/inner/.astra/records/u1/output1.json")
    ]
    assert report.statuses["through_alias#u1"].stale_inputs == ("inner.output1",)
    assert report.statuses["through_folders#u1"].stale_inputs == ("stage.inner.output1",)
    assert report.statuses["stage.staged#u1"].stale_inputs == ("inner.output1",)
    assert report.statuses["through_staged#u1"].stale_inputs == ("stage.staged",)
    # The same output in the other universe is another result, with its own record.
    assert statuses(report)["stage.inner.output1#u2"] == ("unchanged", "present")
    assert set(report.statuses) == set(STAGED)


def test_a_record_that_names_its_result_from_the_root_is_misplaced(stages: Path) -> None:
    """MISPLACED_RECORD: at its place, in its output's folder, a record names its result as
    that folder does, `output1#u1`. One that names it by its address from the root, by its
    folders' names or by an alias, names another result than the one whose place it is at."""
    path = stages / "stage" / "inner" / ".astra" / "records" / "u1" / "output1.json"
    for address in ("stage.inner.output1#u1", "inner.output1#u1", "output1", "output1#u2"):
        rewrite(path, lambda value, address=address: value.update(address=address))
        report = api.status(stages)
        found = report.statuses["stage.inner.output1#u1"]
        assert (found.state, found.record) == ("missing", None), address
        assert codes(report, "stage.inner.output1#u1") == ["MISPLACED_RECORD"], address
        (broken,) = found.why
        assert broken.location.file == "stage/inner/.astra/records/u1/output1.json"
        assert f"`{address}`" in broken.message and "`output1#u1`" in broken.message
    rewrite(path, lambda value: value.update(address="output1#u1"))
    assert statuses(api.status(stages)) == STAGED


def test_a_status_asked_from_a_sub_analysiss_folder_is_the_repositorys(stages: Path) -> None:
    """The results in scope start at the root of the repository, whichever of its analyses is
    asked for: the same statuses, by the same ids, each diagnostic at the same file from the top
    of the repository. Only the paths `resolve` gives differ, as they are from the folder asked
    for."""
    (stages / "stage" / "inner" / ".astra" / "records" / "u1" / "output1.json").unlink()
    (stages / "results" / "u2" / "through_staged.json").unlink()
    report = api.status(stages)
    assert statuses(report)["stage.inner.output1#u1"] == ("missing", "absent")
    assert statuses(report)["through_staged#u2"] == ("unchanged", "absent")
    for folder in (stages / "stage", stages / "stage" / "inner"):
        assert api.status(folder) == report
        assert [result.id for result in api.resolve(folder).results] == list(report.statuses)
    from_inner = {result.id: result for result in api.resolve(stages / "stage" / "inner").results}
    assert from_inner["stage.inner.output1#u1"].record_path == ".astra/records/u1/output1.json"
    assert (
        from_inner["through_alias#u1"].record_path == "../../.astra/records/u1/through_alias.json"
    )
    shown = astra("status", str(stages / "stage" / "inner"))
    assert shown.exit_code == 1
    assert (
        shown.stdout.splitlines()[-1] == "10 result(s), 5 unchanged, 4 stale, 1 missing; 2 absent"
    )


def test_a_sub_analysiss_result_is_compared_with_its_file_and_the_roots_universes(
    stages: Path,
) -> None:
    """STALE_RESULT: a checker reads the output in its analysis's own file and its universe at
    the root of the repository, both at the record's commit (Results *place*). The root selects
    another option for `inner`'s decision in `u1`, by the alias where it was by the folders'
    names before, and `inner`'s result there is stale; `inner`'s command changes, and both its
    results are, each at its record in `inner`'s folder."""
    commit = head(stages)[:12]
    text = STAGES.replace("{inner.decision1: a}", "{stage.inner.decision1: a}")
    (stages / "astra.yaml").write_text(text)
    assert statuses(api.status(stages)) == STAGED  # another key for the same decision and option
    (stages / "astra.yaml").write_text(
        STAGES.replace("{inner.decision1: a}", "{inner.decision1: b}")
    )
    report = api.status(stages)
    assert messages(report, "stage.inner.output1#u1") == [
        f"`decision1` selects `b` in `u1`, where it selected `a` at {commit}"
    ]
    assert statuses(report)["stage.inner.output1#u2"] == ("unchanged", "present")
    assert report.statuses["stage.staged#u1"].stale_inputs == ("inner.output1",)
    assert report.statuses["stage.staged#u1"].why == ()
    (stages / "astra.yaml").write_text(STAGES)
    (stages / "stage" / "inner" / "astra.yaml").write_text(INNER.replace("python", "python3"))
    report = api.status(stages)
    for universe in ("u1", "u2"):
        (broken,) = report.statuses[f"stage.inner.output1#{universe}"].why
        assert (broken.code, broken.location.file) == (
            "STALE_RESULT",
            f"stage/inner/.astra/records/{universe}/output1.json",
        )
        assert broken.message.startswith("its recipe's command")
    assert {state for state, _ in statuses(report).values()} == {"stale"}


def test_evidence_citing_a_result_by_either_address_gets_that_results_status(stages: Path) -> None:
    """Evidence citing `inner.output1#u1` and `stage.inner.output1#u1` cites the one result
    `output1` of `stage/inner` has in `u1`, whichever address the `artifact` gives, and gets its
    status."""
    cites = ("stage.inner.output1#u1",)
    assert cited(api.resolve(stages), api.status(stages)) == [
        ("findings.insight1", 0, cites, "unchanged"),
        ("findings.insight1", 1, cites, "unchanged"),
    ]
    (stages / "stage" / "inner" / ".astra" / "records" / "u1" / "output1.json").unlink()
    evidence = api.status(stages).evidence
    assert [each.state for each in evidence] == ["missing", "missing"]
    assert [[d.code for d in each.why] for each in evidence] == [["STALE_EVIDENCE"]] * 2


CITED = """\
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
    inputs: [input1, subanalysis.output1]
    decisions: [decision1]
    recipe:
      command: >-
        python src/output1.py '{inputs.input1}' '{inputs.subanalysis.output1}'
        '{decisions.decision1}' '{output}'
universes:
  u1:
    decisions: {decision1: a, subanalysis.decision1: a}
  u2:
    decisions: {decision1: b, subanalysis.decision1: b}
findings:
  insight1:
    claim: The decision of subanalysis changes its output.
    evidence: [{artifact: subanalysis.output1}]
"""
"""A root that reads `subanalysis`'s `output1`, by its folder's name, and cites it without a
pin."""

CITING_SUBANALYSIS = """\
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
  unread:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python src/unread.py '{decisions.decision1}' '{output}'
findings:
  own:
    claim: Its decision changes its output.
    evidence:
      - artifact: output1
      - artifact: unread
"""
"""`subanalysis`, whose evidence cites its `output1`, built per universe, and `unread`, which
nothing reads."""


def test_a_sub_analysiss_evidence_gets_a_status(tmp_path: Path) -> None:
    """A check covers the evidence of every analysis of the repository. `subanalysis`'s `own`
    cites `output1`, which the root reads, and `unread`, which nothing reads: an output needs
    no reference to be in scope, so each cites its results in each of the root's universes, as
    the root's evidence does. A missing one fails the check (`STALE_EVIDENCE`), located in the
    file that holds it."""
    files = {
        "astra.yaml": CITED,
        "data/input1.csv": "1\n",
        "subanalysis/astra.yaml": CITING_SUBANALYSIS,
        "subanalysis/data/input1.csv": "2\n",
    }
    top = repository(tmp_path, files)
    build(top)
    cites = ("subanalysis.output1#u1", "subanalysis.output1#u2")
    unread = ("subanalysis.unread#u1", "subanalysis.unread#u2")
    report = api.status(top)
    assert set(report.statuses) == {*cites, *unread, "output1#u1", "output1#u2"}
    assert cited(api.resolve(top), report) == [
        ("findings.insight1", 0, cites, "unchanged"),
        ("subanalysis.findings.own", 0, cites, "unchanged"),
        ("subanalysis.findings.own", 1, unread, "unchanged"),
    ]
    (top / "subanalysis" / ".astra" / "records" / "u2" / "output1.json").unlink()
    report = api.status(top)
    assert [e.state for e in report.evidence] == ["missing", "missing", "unchanged"]
    assert [(d.code, d.location.file, d.location.pointer) for d in report.evidence[1].why] == [
        ("STALE_EVIDENCE", "subanalysis/astra.yaml", "/findings/own/evidence/0/artifact")
    ]
    result = astra("status", str(top))
    assert result.exit_code == 1
    lines = result.stdout.splitlines()
    at = lines.index("subanalysis.findings.own evidence 0  missing")
    assert lines[at + 1].endswith(
        "error STALE_EVIDENCE the evidence cites `subanalysis.output1#u1`, "
        "`subanalysis.output1#u2`: one of them is missing"
    )


UNREFERENCED = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  varied:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python src/varied.py '{decisions.decision1}' '{output}'
  once:
    type: metric
    format: json
    recipe:
      command: python src/once.py '{output}'
findings:
  own:
    claim: Its decision changes its output.
    evidence:
      - artifact: varied
      - artifact: once
"""
"""A stage that nothing refers to: `varied`, built per universe with its own decision, `once`,
built once, and evidence that cites each."""


def test_a_sub_analysis_that_nothing_refers_to_has_its_results_in_scope(tmp_path: Path) -> None:
    """Results in scope start from the outputs of every analysis of the repository: the root
    names nothing of `stage`, whose results are a check's all the same, in each of the root's
    universes, each with its record and its bytes in `stage`'s folder, and its evidence takes
    their status."""
    root = MINIMAL + "universes:\n  u1: {decisions: {stage.decision1: a}}\n"
    top = repository(tmp_path, {"astra.yaml": root, "stage/astra.yaml": UNREFERENCED})
    assert statuses(api.status(top)) == {
        "result": ("missing", "absent"),
        "stage.varied#u1": ("missing", "absent"),
        "stage.once": ("missing", "absent"),
    }
    assert [e.state for e in api.status(top).evidence] == ["missing", "missing"]
    build(top)
    report = api.status(top)
    assert statuses(report) == {
        "result": ("unchanged", "present"),
        "stage.varied#u1": ("unchanged", "present"),
        "stage.once": ("unchanged", "present"),
    }
    assert records(top) == [
        ".astra/records/result.json",
        "stage/.astra/records/once.json",
        "stage/.astra/records/u1/varied.json",
    ]
    places = {r.id: (r.address, r.record_path, r.file_path) for r in api.resolve(top).results}
    assert places["stage.varied#u1"] == (
        "varied#u1",
        "stage/.astra/records/u1/varied.json",
        "stage/results/u1/varied.json",
    )
    assert cited(api.resolve(top), report) == [
        ("stage.findings.own", 0, ("stage.varied#u1",), "unchanged"),
        ("stage.findings.own", 1, ("stage.once",), "unchanged"),
    ]
    assert api.status(top / "stage") == report
    (top / "stage" / "src").mkdir()
    edited = UNREFERENCED.replace("python src/once.py", "python3 src/once.py")
    (top / "stage" / "astra.yaml").write_text(edited)
    report = api.status(top)
    assert statuses(report)["stage.once"] == ("stale", "present")
    assert [e.state for e in report.evidence] == ["unchanged", "stale"]


def test_a_sub_analysiss_evidence_that_cites_no_result_is_missing(tmp_path: Path) -> None:
    """Evidence cites an output's results in the root's universes, and none means `missing`: the
    repository has no universes, so `varied`, built per universe, has no result. A check covers
    the evidence of every analysis of the repository, whether or not it cites a result in
    scope, so this one fails it (`STALE_EVIDENCE`), in the stage's file; `once` is cited as
    built."""
    top = repository(tmp_path, {"astra.yaml": MINIMAL, "stage/astra.yaml": UNREFERENCED})
    build(top)
    report = api.status(top)
    assert statuses(report) == {
        "result": ("unchanged", "present"),
        "stage.once": ("unchanged", "present"),
    }
    assert cited(api.resolve(top), report) == [
        ("stage.findings.own", 0, (), "missing"),
        ("stage.findings.own", 1, ("stage.once",), "unchanged"),
    ]
    (broken,) = report.evidence[0].why
    assert (broken.code, broken.level, broken.location.file, broken.location.pointer) == (
        "STALE_EVIDENCE",
        "error",
        "stage/astra.yaml",
        "/findings/own/evidence/0/artifact",
    )
    assert astra("status", str(top)).exit_code == 1


# --- Results from a commit ---


LIB = """\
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
  once:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
universes:
  v1:
    decisions: {d: b}
"""
"""An analysis at the top of a repository of its own: `out`, built in its universe `v1`, and
`once`, built once."""

FROM_COMMIT = """\
spec_version: "0.1.0"
analyses:
  pinned: %s
outputs:
  result:
    type: table
    format: csv
    inputs: [%s]
    recipe:
      command: python make.py {inputs} '{output}'
findings:
  insight1:
    claim: The pinned analysis's once is cited, and read by nothing.
    evidence:
      - artifact: pinned.once
"""
"""A root that reads something of `pinned`, and cites its `once`: given `pinned`'s declaration
(a flow map), at a commit that holds its records, and what `result` reads of it."""


def test_results_of_an_analysis_from_a_commit_are_read_through_their_records(
    tmp_path: Path,
) -> None:
    """`LIB` is built at `A` and its records committed in `B`, which the root declares, in the
    repository that holds it, got from its `url`. Its results are read through their records at
    `B`, unchanged where nothing changed between `A` and `B`; only `out`, which a result in
    scope reads, gets a bytes status, from what `B` holds."""
    remote = repository(tmp_path / "remote", {"astra.yaml": LIB})
    build(remote)
    holding = head(repository(remote, {}))
    url = remote.as_uri()
    text = FROM_COMMIT % (f"{{url: '{url}', commit: '{holding}'}}", "pinned.out#v1")
    top = repository(tmp_path / "top", {"astra.yaml": text})
    report = api.status(top)
    assert statuses(report) == {
        "pinned.out#v1": ("unchanged", "present"),
        "result": ("missing", "absent"),
        "pinned.once": ("unchanged", None),
    }
    # A record at a commit names its result as its own repository does, from its own folder.
    found = report.statuses["pinned.out#v1"].record
    assert found is not None and found.address == "out#v1"
    results = {result.id: result for result in api.resolve(top).results}
    # A result says itself which tree it is kept in: a commit's, or the working tree.
    assert {id_: result.commit for id_, result in results.items()} == {
        "pinned.out#v1": api.Commit(holding, url),
        "result": None,
        "pinned.once": api.Commit(holding, url),
    }
    with pytest.raises(ValueError, match="is a result from the commit"):
        run = api.Generation(holding, ENVIRONMENT, api.Runner("a-runner", "1"))
        api.write_record(top, results["pinned.out#v1"], "sha256:" + "0" * 64, 1, run)
    assert git(top, "status", "--porcelain") == ""
    assert cited(api.resolve(top), report) == [
        ("findings.insight1", 0, ("pinned.once",), "unchanged")
    ]


CHAINED = (
    LIB.replace(
        "universes:\n  v1:\n    decisions: {d: b}\n",
        "  twice:\n    type: metric\n    format: json\n    inputs: [once]\n"
        "    recipe:\n      command: python make.py {inputs} '{output}'\n",
    )
    .replace("    decisions: [d]\n", "")
    .replace("'{decisions.d}' ", "")
)
"""`LIB` as a sub-analysis, with no universes and nothing built per universe, whose `twice`
reads its `once`."""

BUILDING = """\
spec_version: "0.1.0"
outputs:
  first:
    type: table
    format: csv
    inputs: [lib.twice, lib.out]
    recipe:
      command: python make.py {inputs} '{output}'
"""
"""A root that reads `twice` and `out` of the sub-analysis in `lib/`, so that building it
builds them."""


def test_a_result_of_an_analysis_from_a_commit_that_a_result_in_scope_reads_has_its_bytes(
    tmp_path: Path,
) -> None:
    """ABSENT_RESULT: only a result of an analysis from a commit that no result in scope reads
    is left out. `once` is read by `twice`, itself read through its record, so it gets a bytes
    status from what `B` holds, which hasn't its bytes: `absent`, and ABSENT_RESULT, at its
    default place in that commit, in `lib`'s folder there."""
    top = repository(tmp_path, {"astra.yaml": BUILDING, "lib/astra.yaml": CHAINED})
    build(top)
    (top / "lib" / "results" / "once.json").unlink()
    holding = head(repository(top, {}))
    shutil.rmtree(top / "lib")  # `lib` is the commit's alone, with what the root built there
    declared = f"{{path: ., commit: '{holding}'}}"
    root = FROM_COMMIT.split("findings:")[0] % (declared, "pinned.lib.twice")
    report = api.status(repository(top, {"astra.yaml": root}))
    assert statuses(report) == {
        "pinned.lib.twice": ("unchanged", "present"),
        "pinned.lib.once": ("unchanged", "absent"),
        "result": ("missing", "absent"),
    }
    (broken,) = report.statuses["pinned.lib.once"].why
    assert (broken.code, broken.location.file, broken.location.commit) == (
        "ABSENT_RESULT",
        "lib/results/once.json",
        holding,
    )


def test_a_result_of_an_analysis_from_a_commit_is_stale_where_its_commit_changed_it(
    tmp_path: Path,
) -> None:
    """Unchanged only where nothing STALE_RESULT compares changed between the commit its
    record names, `A`, and the declared one, `B`; and a result made from it is stale too,
    through the entry that reads it."""
    top = repository(tmp_path, {"astra.yaml": BUILDING, "lib/astra.yaml": CHAINED})
    build(top)
    edited = CHAINED.replace("python make.py {inputs}", "python3 make.py {inputs}")
    holding = head(repository(top, {"lib/astra.yaml": edited}))
    shutil.rmtree(top / "lib")  # `lib` is the commit's alone, reached there by its name
    root = FROM_COMMIT % (f"{{path: ., commit: '{holding}'}}", "pinned.lib.twice")
    repository(top, {"astra.yaml": root.replace("pinned.once", "pinned.lib.once")})
    build(top)
    report = api.status(top)
    assert set(report.statuses) == {"pinned.lib.twice", "pinned.lib.once", "result"}
    assert statuses(report)["pinned.lib.twice"] == ("stale", "present")
    assert errors(report.statuses["pinned.lib.twice"]) == ["STALE_RESULT"]
    (broken,) = report.statuses["pinned.lib.twice"].why
    assert (broken.location.file, broken.location.commit) == (
        "lib/.astra/records/twice.json",
        holding,
    )
    assert statuses(report)["pinned.lib.once"] == ("unchanged", "present")
    found = report.statuses["result"]
    assert (found.state, found.why, found.stale_inputs) == ("stale", (), ("pinned.lib.twice",))


PRODUCER = """\
spec_version: "0.1.0"
analyses:
  calibration: {path: stage}
universes:
  original: {decisions: {calibration.value: a}}
findings:
  sample:
    claim: The stage produced a sample.
    evidence: [{artifact: calibration.sample}]
"""
"""A root as it was written before results were kept with their outputs: it declares its
stage, and its universe selects the stage's decision through the declaration."""

SAMPLING = """\
spec_version: "0.1.0"
decisions:
  value: {options: {a: {}, b: {}}}
outputs:
  sample:
    type: data
    format: txt
    decisions: [value]
    recipe:
      command: echo '{decisions.value}' > '{output}'
"""

REPLAYING = """\
spec_version: "0.1.0"
analyses:
  earlier: {path: ., commit: "%s"}
  later: {path: ., commit: "%s"}
universes:
  earlier_original: {analysis: earlier, universe: original}
  later_original: {analysis: later, universe: original}
outputs:
  replay:
    type: data
    format: txt
    inputs: [earlier.stage.sample#earlier_original, later.stage.sample#later_original]
    recipe:
      command: cat {inputs} > '{output}'
"""
"""A root that reads the stage's `sample` at two commits of its own repository, each in that
commit's own `original`."""


def test_a_result_at_a_commit_recorded_at_its_root_is_read_where_it_was_recorded(
    tmp_path: Path,
) -> None:
    """Results *place*: for a sub-analysis's result built in a universe and read at a commit,
    the record in its output's folder comes first; where that commit has none, the record and
    bytes are where the producer kept them then, at the root of its repository under the alias
    that led to the stage (`calibration.sample#original`). In the working tree, that record is
    no record of the result: only what is read at a commit is read so."""
    top = repository(tmp_path, {"astra.yaml": PRODUCER, "stage/astra.yaml": SAMPLING})
    built = head(top)
    made = digest_bytes(b"a\n")
    record = {
        "spec_version": "0.1.0",
        "address": "calibration.sample#original",
        "content_hash": made.content_hash,
        "size": made.size,
        "generated_by": {
            "commit": built,
            "environment": {"iri": ENVIRONMENT.iri},
            "runner": {"id": RUNNER.id, "version": RUNNER.version},
        },
    }
    kept_at_the_root = {
        ".astra/records/original/calibration.sample.json": json.dumps(record),
        "results/original/calibration.sample.txt": "a\n",
    }
    old = head(repository(top, kept_at_the_root))
    report = api.status(top)
    assert statuses(report) == {"stage.sample#original": ("missing", "absent")}
    assert [(d.code, d.location.file) for d in report.statuses["stage.sample#original"].why] == [
        ("MISSING_RECORD", "stage/.astra/records/original/sample.json")
    ]
    # The next commit records it in the stage, and leaves other bytes at the root.
    kept_in_the_stage = {
        "stage/.astra/records/original/sample.json": json.dumps(
            {**record, "address": "sample#original"}
        ),
        "stage/results/original/sample.txt": "a\n",
        "results/original/calibration.sample.txt": "obsolete\n",
    }
    new = head(repository(top, kept_in_the_stage))
    assert statuses(api.status(top)) == {"stage.sample#original": ("unchanged", "present")}
    git(top, "rm", "--quiet", "-r", ".astra", "results", "stage")
    repository(top, {"astra.yaml": REPLAYING % (old, new)})
    results = {result.commit.id: result for result in api.resolve(top).results if result.commit}
    assert (results[old].address, results[old].record_path, results[old].file_path) == (
        "calibration.sample#original",
        ".astra/records/original/calibration.sample.json",
        "results/original/calibration.sample.txt",
    )
    assert (results[new].address, results[new].record_path, results[new].file_path) == (
        "sample#original",
        "stage/.astra/records/original/sample.json",
        "stage/results/original/sample.txt",
    )
    report = api.status(top)
    assert statuses(report) == {
        results[old].id: ("unchanged", "present"),
        results[new].id: ("unchanged", "present"),
        "replay": ("missing", "absent"),
    }
    for commit in (old, new):
        found = report.statuses[results[commit].id]
        assert found.why == ()
        assert found.record is not None and found.record.address == results[commit].address
    # A runner reads each at its commit, where its record says its bytes are.
    build(top)
    report = api.status(top)
    assert statuses(report)["replay"] == ("unchanged", "present")
    assert set(recorded(report.statuses["replay"]).values()) == {made}


def test_a_submodules_results_are_read_at_the_commit_its_gitlink_records(tmp_path: Path) -> None:
    """A submodule is a repository of its own, read at the commit its gitlink has in HEAD: its
    results are results from a commit, read through the records that commit holds, in its own
    universes, whatever its checkout holds, and never written."""
    lib = repository(tmp_path / "lib", {"astra.yaml": LIB})
    build(lib)
    pinned = head(repository(lib, {}))
    text = FROM_COMMIT.split("analyses:")[0] + FROM_COMMIT.split("  pinned: %s\n")[1]
    text = text.replace("pinned.once", "lib.once") % "lib.out#v1"
    top = repository(tmp_path / "top", {"astra.yaml": text})
    git(top, "submodule", "add", "--quiet", lib.as_uri(), "lib")
    repository(top, {})
    build(top)
    report = api.status(top)
    assert statuses(report) == {
        "lib.out#v1": ("unchanged", "present"),
        "result": ("unchanged", "present"),
        "lib.once": ("unchanged", None),
    }
    results = {result.id: result for result in api.resolve(top).results}
    assert results["lib.out#v1"].commit is not None and results["lib.out#v1"].commit.id == pinned
    assert (results["lib.out#v1"].address, results["lib.out#v1"].record_path) == (
        "out#v1",
        ".astra/records/v1/out.json",
    )
    assert results["lib.out#v1"].command is None
    with pytest.raises(ValueError, match="is a result from the commit"):
        run = api.Generation(pinned, ENVIRONMENT, RUNNER)
        api.write_record(top, results["lib.once"], "sha256:" + "0" * 64, 1, run)
    # The checkout moves on, and loses its records: the gitlink HEAD has still names `pinned`.
    git(top / "lib", "rm", "--quiet", "-r", ".astra", "results")
    git(top / "lib", "commit", "--quiet", "--message", "moved on")
    assert api.status(top) == report
    assert cited(api.resolve(top), report) == [("findings.insight1", 0, ("lib.once",), "unchanged")]


# --- An analysis that breaks a MUST has no statuses ---


UNDETERMINED = """\
  broken:
    type: table
    format: csv
    inputs: [nothing]
    recipe:
      command: python src/broken.py '{inputs}' '{output}'
  reader:
    type: table
    format: csv
    inputs: [broken]
    recipe:
      command: python src/reader.py '{inputs}' '{output}'
"""
"""Two outputs for the worked example: `broken` reads an address that names nothing, and
`reader` reads `broken`."""

INVALID_WORKED = WORKED_EXAMPLE.replace("\nuniverses:", UNDETERMINED + "\nuniverses:").replace(
    "      - artifact: output2\n", "      - artifact: output2\n      - artifact: reader\n"
)
"""The worked example, broken by `UNDETERMINED`, with evidence citing `reader` too."""

CYCLE = MINIMAL + "".join(
    f"  {id_}:\n    type: metric\n    format: json\n    inputs: [{reads}]\n"
    "    recipe:\n      command: python make.py '{inputs}' '{output}'\n"
    for id_, reads in (("first", "second"), ("second", "first"))
)
"""Two outputs that read each other, beside `result`."""


@pytest.mark.parametrize(
    ("text", "broken"),
    [
        pytest.param(INVALID_WORKED, ["UNRESOLVED_ADDRESS"], id="an address that names nothing"),
        pytest.param(CYCLE, ["OUTPUT_CYCLE", "OUTPUT_CYCLE"], id="two outputs on a cycle"),
        pytest.param(
            MINIMAL.replace("type: metric", "type: plot"),
            ["INVALID_VALUE"],
            id="a file that isn't a valid document",
        ),
    ],
)
def test_an_analysis_that_breaks_a_must_isnt_checked(
    worked: Path, text: str, broken: list[str]
) -> None:
    """An analysis that breaks a `MUST` resolves to nothing, so it has no results in scope to
    give statuses to, not even those the error leaves alone: `status` raises, with the
    validator's report, which says where."""
    (worked / "astra.yaml").write_text(text)
    with pytest.raises(api.InvalidAnalysisError) as raised:
        api.status(worked)
    report = raised.value.report
    assert not report.valid
    assert [d.code for d in report.diagnostics if d.level == "error"] == broken


# --- Bytes that a large-file tool keeps: a stand-in at the file's path ---


def annexed(top: Path, path: str, *, fetched: bool, backend: str = "SHA256E") -> None:
    """Put at `path` the link git-annex keeps in a locked file's place, with the file's content
    in the object store or, not `fetched`, nowhere."""
    file = top / path
    data = file.read_bytes()
    hashed = hashlib.sha256(data) if backend.startswith("SHA256") else hashlib.md5(data)
    key = f"{backend}-s{len(data)}--{hashed.hexdigest()}{file.suffix}"
    store = top / ".git" / "annex" / "objects" / "Jx" / "3M" / key
    file.unlink()
    file.symlink_to(os.path.relpath(store / key, file.parent))
    if fetched:
        store.mkdir(parents=True)
        (store / key).write_bytes(data)


def pointed(top: Path, path: str, tool: str) -> None:
    """Put at `path` the pointer file a tool keeps there while the file's content isn't: an
    unlocked git-annex file's, or Git LFS's."""
    file = top / path
    data = file.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if tool == "git-annex":
        file.write_text(f"/annex/objects/SHA256E-s{len(data)}--{digest}{file.suffix}\n")
    else:
        lines = ("version https://git-lfs.github.com/spec/v1", f"oid sha256:{digest}")
        file.write_text("\n".join((*lines, f"size {len(data)}", "")))


def dvc(top: Path, path: str) -> None:
    """Put beside `path` the file DVC keeps for it, tracked: it gives an MD5, and no SHA-256."""
    file = top / path
    md5 = hashlib.md5(file.read_bytes()).hexdigest()
    text = f"outs:\n- md5: {md5}\n  size: {file.stat().st_size}\n  path: {file.name}\n"
    (top / f"{path}.dvc").write_text(text)
    git(top, "add", f"{path}.dvc")


NOT_FETCHED: dict[str, Callable[[Path, str], None]] = {
    "git-annex, locked": lambda top, path: annexed(top, path, fetched=False),
    "git-annex, unlocked": lambda top, path: pointed(top, path, "git-annex"),
    "Git LFS": lambda top, path: pointed(top, path, "Git LFS"),
}
"""A file's content left out of the clone, as each tool that gives its SHA-256 leaves it."""


def test_a_result_kept_by_git_annex_is_present_through_its_link(worked: Path) -> None:
    """A locked git-annex file is a link into the object store: once fetched, reading the
    result's file gives its recorded bytes, so they are present."""
    annexed(worked, "results/u1/output1.json", fetched=True)
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    status = report.statuses["output1#u1"]
    assert (status.bytes, status.why) == (api.Bytes("present", "git-annex"), ())


@pytest.mark.parametrize("kept", sorted(NOT_FETCHED))
def test_a_result_that_isnt_fetched_is_unchanged_with_its_bytes_absent(
    worked: Path, kept: str
) -> None:
    """A stand-in for the recorded bytes is at the result's file, and the bytes aren't in this
    clone: the result is up to date, as is what reads it, and no rule is broken. Its bytes say
    which tool keeps them, for a runner to fetch them."""
    NOT_FETCHED[kept](worked, "results/u1/output1.json")
    report = api.status(worked)
    assert statuses(report) == {**UNCHANGED, "output1#u1": ("unchanged", "absent")}
    status = report.statuses["output1#u1"]
    assert (status.bytes, status.why) == (api.Bytes("absent", kept.partition(",")[0]), ())
    shown = astra("status", str(worked))
    assert shown.exit_code == 0
    assert f"output1#u1  unchanged  absent, kept by {kept.partition(',')[0]}  " in shown.stdout
    assert "ABSENT_RESULT" not in shown.stdout


def test_a_stand_in_for_other_bytes_than_the_recorded_ones_breaks_absent_result(
    worked: Path,
) -> None:
    (worked / "results" / "u1" / "output1.json").write_text("other bytes")
    pointed(worked, "results/u1/output1.json", "Git LFS")
    status = api.status(worked).statuses["output1#u1"]
    assert (status.state, status.bytes) == ("unchanged", api.Bytes("absent", "Git LFS"))
    (broken,) = status.why
    assert (broken.code, broken.level) == ("ABSENT_RESULT", "warning")
    assert "the Git LFS stand-in at results/u1/output1.json is for other bytes" in broken.message


def test_a_result_kept_by_dvc_is_present_once_fetched_and_absent_before(worked: Path) -> None:
    """DVC keeps a file beside the result's, which gives no SHA-256: with the bytes at the
    result's file they are compared with the record's; without them, the DVC file is taken to
    stand for them."""
    dvc(worked, "results/u1/output1.json")
    status = api.status(worked).statuses["output1#u1"]
    assert (status.state, status.bytes, status.why) == (
        "unchanged",
        api.Bytes("present", "DVC"),
        (),
    )
    (worked / "results" / "u1" / "output1.json").unlink()
    report = api.status(worked)
    assert statuses(report) == {**UNCHANGED, "output1#u1": ("unchanged", "absent")}
    status = report.statuses["output1#u1"]
    assert (status.bytes, status.why) == (api.Bytes("absent", "DVC"), ())


def test_each_inputs_bytes_are_in_the_report(worked: Path) -> None:
    """By the input's ref: present where reading its file gives its content, through a
    git-annex link too."""
    assert api.status(worked).inputs == {"inputs.input1": api.Bytes("present")}
    annexed(worked, "data/input1.csv", fetched=True)
    report = api.status(worked)
    assert report.inputs == {"inputs.input1": api.Bytes("present", "git-annex")}
    assert statuses(report) == UNCHANGED


@pytest.mark.parametrize("kept", sorted(NOT_FETCHED))
def test_an_input_that_isnt_fetched_leaves_its_results_unchanged(worked: Path, kept: str) -> None:
    """Its stand-in gives its content's SHA-256, which is compared with what each record says
    was read: the analysis is valid and up to date with none of the input's content here."""
    NOT_FETCHED[kept](worked, "data/input1.csv")
    assert api.validate(worked).valid
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    assert report.inputs == {"inputs.input1": api.Bytes("absent", kept.partition(",")[0])}
    shown = astra("status", str(worked))
    assert shown.exit_code == 0
    assert f"inputs.input1  absent, kept by {kept.partition(',')[0]}\n" in shown.stdout


def test_an_input_kept_by_dvc_is_compared_only_once_fetched(worked: Path) -> None:
    """A DVC file gives an MD5, which a record's SHA-256 can't be compared with: with the
    content at the input's path the results are unchanged, and without it they are stale."""
    dvc(worked, "data/input1.csv")
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    assert report.inputs == {"inputs.input1": api.Bytes("present", "DVC")}
    (worked / "data" / "input1.csv").unlink()
    assert api.validate(worked).valid
    report = api.status(worked)
    assert report.inputs == {"inputs.input1": api.Bytes("absent", "DVC")}
    assert {state for state, _ in statuses(report).values()} == {"stale"}
    (message,) = messages(report, "output1#u1")
    assert "only a stand-in that gives no SHA-256" in message


def test_a_git_annex_key_that_gives_no_sha256_is_compared_once_fetched(worked: Path) -> None:
    """A key of another backend than SHA-256 says nothing a record can be compared with: the
    content is hashed where the link leads to it, and can't be told where it doesn't."""
    annexed(worked, "data/input1.csv", fetched=True, backend="MD5E")
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    assert report.inputs == {"inputs.input1": api.Bytes("present", "git-annex")}
    shutil.rmtree(worked / ".git" / "annex")
    report = api.status(worked)
    assert report.inputs == {"inputs.input1": api.Bytes("absent", "git-annex")}
    assert statuses(report)["output1#u1"] == ("stale", "present")


def test_a_link_that_is_no_stand_ins_is_followed_nowhere(worked: Path, tmp_path: Path) -> None:
    """A link dressed as git-annex's, whose target leaves the tree, is no stand-in: what it
    leads to is neither read nor said to be there. As an input it is no file, so the analysis
    is invalid; as a result's bytes, they are absent."""
    outside = tmp_path / "outside.csv"
    outside.write_text("1\n")  # what `data/input1.csv` holds
    link = "../decoy/annex/objects/../../../../outside.csv"
    (worked / "decoy" / "annex" / "objects").mkdir(parents=True)
    (worked / "results" / "u1" / "output1.json").unlink()
    (worked / "results" / "u1" / "output1.json").symlink_to(f"../{link}")
    status = api.status(worked).statuses["output1#u1"]
    assert status.bytes == api.Bytes("absent")
    assert [(d.code, d.message) for d in status.why] == [
        ("ABSENT_RESULT", "no file is at results/u1/output1.json, the result's default place")
    ]
    (worked / "data" / "input1.csv").unlink()
    (worked / "data" / "input1.csv").symlink_to(link)
    assert (worked / "data" / "input1.csv").read_text() == "1\n"
    assert [d.code for d in api.validate(worked).diagnostics] == ["MISSING_INPUT_FILE"]


def test_what_dvc_links_from_a_cache_outside_the_repository_is_present(
    worked: Path, tmp_path: Path
) -> None:
    """DVC's cache can be anywhere, and its `symlink` cache type leaves a link at the path:
    it is followed, for a result's bytes and for an input's content alike."""
    cache = tmp_path / "shared-cache"
    cache.mkdir()
    for path in ("results/u1/output1.json", "data/input1.csv"):
        dvc(worked, path)
        kept = cache / path.replace("/", "-")
        (worked / path).rename(kept)
        (worked / path).symlink_to(kept)
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    assert report.statuses["output1#u1"].bytes == api.Bytes("present", "DVC")
    assert report.inputs == {"inputs.input1": api.Bytes("present", "DVC")}


def test_each_file_is_looked_at_once_however_many_results_read_it(
    worked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`input1` is read by `output1` in two universes, and reported among the inputs."""
    from astra._internal.sources import standins

    looked: list[str] = []
    look = standins.look

    def counted(reader: Any, path: str, known: Any) -> standins.Found:
        looked.append(path)
        return look(reader, path, known)

    monkeypatch.setattr(standins, "look", counted)
    report = api.status(worked)
    assert statuses(report) == UNCHANGED
    assert sorted(looked) == sorted(set(looked))
    assert looked.count("data/input1.csv") == 1


# --- The report as JSON ---


def test_the_report_as_json_holds_each_status_by_result_id(worked: Path) -> None:
    """The commit it was read at, each result's status by its id, in the results' order, with
    what it breaks and what its record says, which names the environment and the runner that
    says what it holds; then the evidence. A field with no value is left out, never null."""
    (worked / "results" / "output2.csv").unlink()
    report = api.status(worked)
    shape = report.to_json()
    assert json.loads(json.dumps(shape)) == shape
    assert list(shape) == ["head", "statuses", "evidence", "inputs", "schema_version"]
    assert shape["head"] == git(worked, "rev-parse", "HEAD").strip()
    assert list(shape["statuses"]) == ["output1#u1", "output1#u2", "output2"]
    record = json.loads((worked / ".astra" / "records" / "output2.json").read_text("utf-8"))
    assert record["generated_by"]["environment"] == {"iri": ENVIRONMENT.iri}
    assert shape["statuses"]["output2"] == {
        "state": "unchanged",
        "bytes": {"state": "absent"},
        "record": record,
        "why": [
            {
                "code": "ABSENT_RESULT",
                "level": "warning",
                "message": "no file is at results/output2.csv, the result's default place",
                "location": {"file": "results/output2.csv", "pointer": ""},
                "related": [],
            }
        ],
        "stale_inputs": [],
    }
    assert shape["evidence"] == [
        {"insight": "findings.insight1", "index": 0, "state": "unchanged", "why": []}
    ]
    assert shape["inputs"] == {"inputs.input1": {"state": "present"}}
    assert "null" not in json.dumps(shape)


def test_the_json_says_what_a_result_breaks_and_which_entries_read_what_isnt_unchanged(
    worked: Path,
) -> None:
    """A stale result's `why` holds what it breaks itself, at its record, and `stale_inputs`
    the entries that read a result that isn't unchanged. A status gives what its result's
    record says as `record`, left out where there is none that is the result's."""
    (worked / "data" / "input1.csv").write_text("2\n")
    shape = api.status(worked).to_json()["statuses"]
    one = shape["output1#u1"]
    assert (one["state"], one["stale_inputs"]) == ("stale", [])
    assert [(d["code"], d["level"], d["location"]["file"]) for d in one["why"]] == [
        ("STALE_RESULT", "error", ".astra/records/u1/output1.json")
    ]
    assert one["record"]["address"] == "output1#u1"
    compared = shape["output2"]
    assert (compared["state"], compared["why"]) == ("stale", [])
    assert compared["stale_inputs"] == ["output1#u1", "output1#u2"]
    assert [item["entry"] for item in compared["record"]["generated_by"]["inputs"]] == [
        "output1#u1",
        "output1#u2",
    ]
    (worked / ".astra" / "records" / "output2.json").unlink()
    shape = api.status(worked).to_json()
    assert shape["statuses"]["output2"]["state"] == "missing"
    assert "record" not in shape["statuses"]["output2"]
    (evidence,) = shape["evidence"]
    assert (evidence["state"], [d["code"] for d in evidence["why"]]) == (
        "missing",
        ["STALE_EVIDENCE"],
    )
    assert evidence["why"][0]["location"]["pointer"] == "/findings/insight1/evidence/0/artifact"


# --- astra status ---


def test_astra_status_exits_0_when_every_result_is_unchanged(worked: Path) -> None:
    result = astra("status", str(worked))
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "output1#u1  unchanged  present  .astra/records/u1/output1.json"
    # Under each result with a record, the environment it names and the runner that recorded
    # it, which is the one to say what that environment holds.
    assert lines[1] == f"  made in {ENVIRONMENT.iri} by {RUNNER.id} {RUNNER.version}"
    assert lines[6] == "findings.insight1 evidence 0  unchanged"
    assert lines[-1] == "3 result(s), 3 unchanged, 0 stale, 0 missing; 0 absent"


def test_astra_status_exits_1_when_one_isnt(worked: Path) -> None:
    """Under a result, what it breaks itself, then each entry that reads a result that isn't
    what it was made from."""
    (worked / "data" / "input1.csv").write_text("2\n")
    result = astra("status", str(worked))
    assert result.exit_code == 1
    assert "  error STALE_RESULT the content of `input1`" in result.stdout
    lines = result.stdout.splitlines()
    at = lines.index("output2  stale  present  .astra/records/output2.json")
    assert lines[at + 1 : at + 3] == [
        "  `output1#u1` reads `output1#u1`, which isn't what it was made from",
        "  `output1#u2` reads `output1#u2`, which isn't what it was made from",
    ]
    assert lines[-1] == "3 result(s), 0 unchanged, 3 stale, 0 missing; 0 absent"
    shape = json.loads(astra("status", str(worked), "--json").stdout)
    assert [status["state"] for status in shape["statuses"].values()] == ["stale"] * 3
    assert shape == api.status(worked).to_json()


def test_astra_status_names_the_environment_only_of_a_record_that_is_the_results(
    worked: Path,
) -> None:
    """A result with no record, or one that breaks a rule, has no environment to name."""
    (worked / ".astra" / "records" / "output2.json").unlink()
    (worked / ".astra" / "records" / "u2" / "output1.json").write_text("{")
    result = astra("status", str(worked))
    assert result.exit_code == 1
    assert result.stdout.count("  made in ") == 1
    lines = result.stdout.splitlines()
    at = lines.index(f"  made in {ENVIRONMENT.iri} by {RUNNER.id} {RUNNER.version}")
    assert lines[at - 1].startswith("output1#u1  unchanged")
    broken = lines[lines.index("output1#u2  missing  absent  .astra/records/u2/output1.json") + 1]
    assert broken.startswith("  1:2 error INVALID_RECORD ") and broken.endswith(" (INVALID_SYNTAX)")
    assert lines[-1] == "3 result(s), 1 unchanged, 0 stale, 2 missing; 2 absent"


def test_astra_status_of_an_invalid_analysis_shows_why_and_exits_1(worked: Path) -> None:
    """The errors, as `astra validate` shows them, and no status; with `--json`, the
    validator's report."""
    (worked / "astra.yaml").write_text(INVALID_WORKED)
    result = astra("status", str(worked))
    assert result.exit_code == 1
    assert "UNRESOLVED_ADDRESS" in result.stdout
    assert "result(s), " not in result.stdout
    assert result.stdout == astra("validate", str(worked)).stdout
    report = json.loads(astra("status", str(worked), "--json").stdout)
    assert report == api.validate(worked).to_json()
    assert report["valid"] is False
    assert [d["code"] for d in report["diagnostics"]] == ["UNRESOLVED_ADDRESS"]


def test_astra_status_exits_2_where_it_cant_read(tmp_path: Path) -> None:
    result = astra("status", str(tmp_path / "nothere"))
    assert result.exit_code == 2


# --- Every check code has a case ---


def _pop_an_input(top: Path) -> None:
    rewrite(
        top / ".astra/records/output2.json", lambda value: value["generated_by"]["inputs"].pop()
    )


BREAKING: Mapping[str, Callable[[Path], object]] = {
    "MISSING_RECORD": lambda top: (top / ".astra/records/output2.json").unlink(),
    "INVALID_RECORD": lambda top: (top / ".astra/records/output2.json").write_text("{"),
    "MISPLACED_RECORD": lambda top: shutil.copy(
        top / ".astra/records/u1/output1.json", top / ".astra/records/u2/output1.json"
    ),
    "MISSING_RECORD_INPUTS": _pop_an_input,
    "STALE_RESULT": lambda top: (top / "data/input1.csv").write_text("2\n"),
    "ABSENT_RESULT": lambda top: (top / "results/output2.csv").unlink(),
    "STALE_EVIDENCE": lambda top: (top / "astra.yaml").write_text(
        WORKED_EXAMPLE.replace("{decision1: a}", "{decision1: b}")
    ),
}
"""For each check code, an edit of the built worked example that breaks it. The worked example
as built keeps every one (`test_a_built_analysis_is_unchanged_and_present`)."""


def test_every_check_code_has_a_case() -> None:
    """The codes the checker declares are the check layer's, and each has a case."""
    assert CODES == set(BREAKING) == set(Catalogue.load().codes("check"))


@pytest.mark.parametrize("code", sorted(BREAKING))
def test_the_checker_reports_each_code(worked: Path, code: str) -> None:
    """Each at the level its rule gives: a `MUST` an error, a `SHOULD` a warning."""
    edit = BREAKING[code]
    edit(worked)
    report = api.status(worked)
    found = [broken for status in report.statuses.values() for broken in status.why]
    found += [broken for evidence in report.evidence for broken in evidence.why]
    assert code in {broken.code for broken in found}, found
    catalogue = Catalogue.load()
    assert all(broken.level == catalogue.level(broken.code) for broken in found)


# --- Edits of the worked example, the records committed ---


@pytest.fixture(scope="module")
def committed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The worked example with the scripts its recipes run, built from its commit, its records
    and bytes then committed in a later commit."""
    files = {
        "astra.yaml": WORKED_EXAMPLE,
        "data/input1.csv": "1\n",
        "src/output1.py": "print('output1')\n",
        "src/output2.py": "print('output2')\n",
    }
    top = repository(tmp_path_factory.mktemp("committed"), files)
    build(top)
    return repository(top, {})


def _select(universe: str, option: str) -> Callable[[Path], object]:
    """The edit by which `universe` selects `option` for `decision1`."""
    old = "{decision1: a}" if universe == "u1" else "{decision1: b}"
    text = WORKED_EXAMPLE.replace(
        f"{universe}:\n    decisions: {old}", f"{universe}:\n    decisions: {{decision1: {option}}}"
    )
    assert text != WORKED_EXAMPLE
    return lambda top: (top / "astra.yaml").write_text(text)


Edit = tuple[Callable[[Path], object], tuple[str, str, str], Mapping[str, str], tuple[str, ...]]

EDITS: Mapping[str, Edit] = {
    "`u1` selects another option for `decision1`": (
        _select("u1", "b"),
        ("stale", "unchanged", "stale"),
        {"output1#u1": "`decision1` selects `b` in `u1`, where it selected `a` at {commit}"},
        ("output1#u1",),
    ),
    "`insight1`'s claim is reworded": (
        lambda top: (top / "astra.yaml").write_text(
            WORKED_EXAMPLE.replace("give different results.", "don't give the same results.")
        ),
        ("unchanged", "unchanged", "unchanged"),
        {},
        (),
    ),
    "the script that `output1`'s recipe runs is edited": (
        lambda top: (top / "src/output1.py").write_text("print('edited')\n"),
        ("unchanged", "unchanged", "unchanged"),
        {},
        (),
    ),
    "`data/input1.csv` is changed": (
        lambda top: (top / "data/input1.csv").write_text("2\n"),
        ("stale", "stale", "stale"),
        {
            "output1#u1": "the content of `input1`, data/input1.csv, isn't what the recipe read",
            "output1#u2": "the content of `input1`, data/input1.csv, isn't what the recipe read",
        },
        ("output1#u1", "output1#u2"),
    ),
    "`u2` selects `a`": (
        _select("u2", "a"),
        ("unchanged", "stale", "stale"),
        {"output1#u2": "`decision1` selects `a` in `u2`, where it selected `b` at {commit}"},
        ("output1#u2",),
    ),
}
"""Each edit, the statuses it leaves `output1` in `u1`, `output1` in `u2` and `output2` with,
what the checker says each result that breaks STALE_RESULT itself changed, `{commit}` being the
commit the records name, and the entries through which `output2`, which breaks nothing itself,
reads a result that isn't unchanged."""


@pytest.mark.parametrize("edit", EDITS)
def test_each_edit_gives_its_effect(committed: Path, tmp_path: Path, edit: str) -> None:
    top = Path(shutil.copytree(committed, tmp_path / "top", symlinks=True))
    assert statuses(api.status(top)) == UNCHANGED
    change, effect, said, through = EDITS[edit]
    change(top)
    report = api.status(top)
    assert tuple(s[0] for s in statuses(report).values()) == effect
    commit = git(top, "rev-parse", "HEAD~1").strip()[:12]
    assert {id_: messages(report, id_) for id_ in report.statuses} == {
        id_: [said[id_].format(commit=commit)] if id_ in said else [] for id_ in report.statuses
    }
    assert report.statuses["output1#u1"].stale_inputs == ()
    assert report.statuses["output1#u2"].stale_inputs == ()
    assert report.statuses["output2"].stale_inputs == through
