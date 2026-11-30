"""`validate`: the root `astra.yaml` by the parse and schema rules, UNSUPPORTED_SPEC_VERSION,
NOT_IN_REPOSITORY and MISSING_TOP_ANALYSIS, and the report it gives. The validator rules of the
stack have modules of their own (`test_names.py`, ...)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from astra import api
from astra._internal.analysis import rules, validate
from astra._internal.documents import contract
from astra._internal.documents.catalogue import Catalogue
from tests.conftest import MINIMAL, analysis, git, git_init, head, repository
from tests.spec import SPEC


def pairs(report: api.ValidationReport) -> list[tuple[str, str]]:
    return [(d.code, d.location.pointer) for d in report.diagnostics]


def checked_in_repository(tmp_path: Path, text: str) -> api.ValidationReport:
    return api.validate(analysis(git_init(tmp_path / "repo"), text))


# --- NOT_IN_REPOSITORY, and what is checked outside a repository ---


def test_an_analysis_outside_a_repository_breaks_not_in_repository(outside: Path) -> None:
    report = api.validate(analysis(outside))
    assert pairs(report) == [("NOT_IN_REPOSITORY", "")]
    assert report.diagnostics[0].level == "error"
    assert report.diagnostics[0].location.file == "astra.yaml"
    assert not report.valid


def test_an_analysis_in_a_working_tree_keeps_it(tmp_path: Path) -> None:
    """In the working tree, tracked or not: nothing needs committing."""
    report = api.validate(analysis(git_init(tmp_path)))
    assert (report.diagnostics, report.valid) == ((), True)


def test_an_analysis_in_a_subfolder_is_named_from_the_repository_top(tmp_path: Path) -> None:
    analysis(git_init(tmp_path))
    report = api.validate(analysis(tmp_path / "stage" / "one"))
    assert (report.root, report.diagnostics) == ("stage/one/astra.yaml", ())


# --- MISSING_TOP_ANALYSIS ---


def test_a_root_below_a_top_with_no_astra_yaml_breaks_missing_top_analysis(
    tmp_path: Path,
) -> None:
    """Reported in the root's file, as NOT_IN_REPOSITORY is, though that file is valid, naming
    the top from the root's folder; one with only a `spec_version` at the top keeps it."""
    report = api.validate(analysis(git_init(tmp_path) / "stage" / "one"))
    assert pairs(report) == [("MISSING_TOP_ANALYSIS", "")]
    diagnostic = report.diagnostics[0]
    assert (diagnostic.level, diagnostic.location.file) == ("error", "stage/one/astra.yaml")
    assert diagnostic.message.startswith(
        "the top of this analysis's repository, `../..` from its folder, holds no astra.yaml file"
    )
    assert "put one there" in diagnostic.message
    assert "astra init" not in diagnostic.message
    assert not report.valid
    analysis(tmp_path, 'spec_version: "0.1.0"\n')
    assert api.validate(tmp_path / "stage" / "one").diagnostics == ()


@pytest.mark.parametrize("kind", ["symlink", "folder"])
def test_a_top_astra_yaml_that_is_no_file_breaks_missing_top_analysis(
    tmp_path: Path, kind: str
) -> None:
    """A symlink at the top, though it leads to a valid analysis, or a folder, isn't one."""
    analysis(git_init(tmp_path) / "stage")
    if kind == "symlink":
        (tmp_path / "astra.yaml").symlink_to("stage/astra.yaml")
    else:
        (tmp_path / "astra.yaml").mkdir()
        (tmp_path / "astra.yaml" / "notes.txt").write_text("a folder\n")
    assert pairs(api.validate(tmp_path / "stage")) == [("MISSING_TOP_ANALYSIS", "")]


def test_a_root_at_the_top_keeps_missing_top_analysis(tmp_path: Path) -> None:
    """Whether or not its file is a valid document: the top holds it."""
    analysis(git_init(tmp_path), MINIMAL + "name: Old\n")
    assert pairs(api.validate(tmp_path)) == [("UNKNOWN_FIELD", "")]


def test_missing_top_analysis_is_checked_whatever_the_roots_file_breaks(tmp_path: Path) -> None:
    """As NOT_IN_REPOSITORY is: beside a schema rule its file breaks."""
    report = api.validate(analysis(git_init(tmp_path) / "stage", MINIMAL + "name: Old\n"))
    assert sorted(pairs(report)) == [("MISSING_TOP_ANALYSIS", ""), ("UNKNOWN_FIELD", "")]


def test_a_root_read_at_a_commit_is_judged_at_that_commit(tmp_path: Path) -> None:
    """A folder of a submodule whose top, at the commit its gitlink records, held no astra.yaml
    is judged with that top as its root: MISSING_TOP_ANALYSIS at that commit, with the commit
    and its path in that tree in its location, and DECLARED_ANALYSIS_INVALID on the declaration."""
    lib = repository(tmp_path / "lib", {"inner/astra.yaml": MINIMAL})
    first = head(lib)
    top = git_init(tmp_path / "top")
    git(top, "submodule", "add", "--quiet", lib.as_uri(), "lib")
    root = (
        'spec_version: "0.1.0"\n'
        "analyses: {inner: {path: lib/inner}}\n"
        "outputs:\n"
        "  copy:\n"
        "    type: metric\n"
        "    format: json\n"
        "    inputs: [inner.result]\n"
        "    recipe:\n"
        "      command: cp '{inputs}' '{output}'\n"
    )
    repository(top, {"astra.yaml": root})
    report = api.validate(top)
    found = [(d.code, d.location.file, d.location.commit) for d in report.diagnostics]
    assert found == [
        ("DECLARED_ANALYSIS_INVALID", "astra.yaml", None),
        ("MISSING_TOP_ANALYSIS", "inner/astra.yaml", first),
    ]
    at_commit = report.diagnostics[1]
    assert f"at `{first}`" in at_commit.message
    assert "use a commit whose top holds one" in at_commit.message


@pytest.mark.parametrize(
    "text, code, pointer",
    [
        (MINIMAL + "name: Old\n", "UNKNOWN_FIELD", ""),
        (MINIMAL + "outputs: {}\n", "INVALID_SYNTAX", ""),
        (MINIMAL.replace("0.1.0", "0.2.0"), "UNSUPPORTED_SPEC_VERSION", "/spec_version"),
    ],
)
def test_outside_a_repository_the_parse_and_schema_rules_are_checked(
    outside: Path, text: str, code: str, pointer: str
) -> None:
    """Only the root's own file is checked, by the parse and schema rules.
    NOT_IN_REPOSITORY is about the folder, not the file, so it is reported beside a
    parse or schema rule, or UNSUPPORTED_SPEC_VERSION, that the file breaks."""
    report = api.validate(analysis(outside, text))
    assert pairs(report) == [("NOT_IN_REPOSITORY", ""), (code, pointer)]


def test_outside_a_repository_no_declaration_is_followed(outside: Path) -> None:
    """No other validator rule is checked, and the declarations aren't followed, so a folder that
    isn't there isn't MISSING_DECLARED_ANALYSIS."""
    report = api.validate(analysis(outside, MINIMAL + "analyses: {sub: {path: nothere}}\n"))
    assert pairs(report) == [("NOT_IN_REPOSITORY", "")]


# --- Versions: UNSUPPORTED_SPEC_VERSION ---


@pytest.mark.parametrize("version", ["0.2.0", "1.0.0", "0.0.1", "0.10.0"])
def test_a_version_of_another_minor_breaks_unsupported_spec_version(
    tmp_path: Path, version: str
) -> None:
    """Its schema isn't run, so the unknown field isn't reported."""
    text = MINIMAL.replace("0.1.0", version) + "name: x\n"
    report = checked_in_repository(tmp_path, text)
    assert pairs(report) == [("UNSUPPORTED_SPEC_VERSION", "/spec_version")]
    location = report.diagnostics[0].location
    assert (location.line, location.column) == (1, 15)


@pytest.mark.parametrize("version", ["0.1.0", "0.1.7", "0.1.12"])
def test_every_patch_of_0_1_keeps_it(tmp_path: Path, version: str) -> None:
    assert checked_in_repository(tmp_path, MINIMAL.replace("0.1.0", version)).valid


@pytest.mark.parametrize("version", ['"0.1"', '"0.2.0rc1"', '"00.1.0"', '"v0.1.0"'])
def test_a_malformed_version_is_read_by_the_0_1_schema(tmp_path: Path, version: str) -> None:
    """Not UNSUPPORTED_SPEC_VERSION, but the schema's INVALID_VALUE."""
    report = checked_in_repository(tmp_path, MINIMAL.replace('"0.1.0"', version))
    assert pairs(report) == [("INVALID_VALUE", "/spec_version")]


def test_a_missing_version_is_read_by_the_0_1_schema(tmp_path: Path) -> None:
    """A file written before 0.1 has `version` and `name`: every schema error is reported."""
    text = MINIMAL.replace('spec_version: "0.1.0"', 'version: "0.0.11"\nname: Old')
    report = checked_in_repository(tmp_path, text)
    assert sorted(pairs(report)) == [
        ("MISSING_FIELD", ""),
        ("UNKNOWN_FIELD", ""),
        ("UNKNOWN_FIELD", ""),
    ]


# --- Reading an astra.yaml ---


def test_a_version_written_as_a_number_is_a_number(tmp_path: Path) -> None:
    report = checked_in_repository(tmp_path, MINIMAL.replace('"0.1.0"', "0.1"))
    assert pairs(report) == [("WRONG_TYPE", "/spec_version")]


@pytest.mark.parametrize(
    "text",
    ["", "# only a comment\n", MINIMAL + "---\n" + MINIMAL, "- spec_version\n", "0.1.0\n", "---\n"],
)
def test_a_file_that_isnt_one_document_holding_a_map_breaks_invalid_syntax(
    tmp_path: Path, text: str
) -> None:
    """An `astra.yaml` is a YAML 1.2 document whose content is a map: a file with no document, more
    than one, or a top level that isn't a map is INVALID_SYNTAX."""
    assert pairs(checked_in_repository(tmp_path, text)) == [("INVALID_SYNTAX", "")]


def test_a_quoted_key_is_the_same_key(tmp_path: Path) -> None:
    """`a`, `'a'` and `"a"` are one key, which YAML 1.2 allows once in a map: INVALID_SYNTAX,
    at the second, naming it."""
    text = MINIMAL + "'outputs': {}\n"
    report = checked_in_repository(tmp_path, text)
    assert pairs(report) == [("INVALID_SYNTAX", "")]
    (diagnostic,) = report.diagnostics
    assert (diagnostic.location.line, diagnostic.location.column) == (8, 1)
    assert "the key `outputs` is twice" in diagnostic.message


@pytest.mark.parametrize("number", [".inf", "-.Inf", ".nan"])
def test_a_number_that_isnt_finite_breaks_invalid_syntax(tmp_path: Path, number: str) -> None:
    resources = f"      resources: {{cpus: {number}}}\n      command"
    report = checked_in_repository(tmp_path, MINIMAL.replace("      command", resources))
    assert pairs(report) == [("INVALID_SYNTAX", "")]
    assert report.diagnostics[0].location.line == 7


@pytest.mark.parametrize("key", ["1", "true", "null", "[a]"])
def test_a_key_that_isnt_a_string_breaks_invalid_syntax(tmp_path: Path, key: str) -> None:
    report = checked_in_repository(tmp_path, MINIMAL + f"tags: [x]\n{key}: x\n")
    assert pairs(report) == [("INVALID_SYNTAX", "")]


@pytest.mark.parametrize(
    "tag", ["!!timestamp 2026-10-26", "!!binary aGk=", "!local x", "!!int 1.5"]
)
def test_a_tag_outside_the_core_schema_breaks_invalid_syntax(tmp_path: Path, tag: str) -> None:
    """Read under the core schema, with no tag but its own; and `!!int` doesn't read `1.5`."""
    report = checked_in_repository(tmp_path, MINIMAL + f"label: {tag}\n")
    assert pairs(report) == [("INVALID_SYNTAX", "")]


def test_plain_scalars_are_typed_by_the_core_schema(tmp_path: Path) -> None:
    """A date, `yes`, `1_000` and `0b1` are strings, `0o17` a number, and `2.0` an integer
    (YAML 1.2.2 §10.3.2)."""
    text = MINIMAL.replace(
        "      command", "      resources: {gpus: 2.0, cpus: 0o17}\n      command"
    )
    text += "label: 2026-10-26\ndescription: yes\ntags: [no, on, 1_000, 0b1]\n"
    assert checked_in_repository(tmp_path, text).diagnostics == ()


def test_a_pin_needs_no_quotes_and_a_url_needs_none_in_a_flow_map(tmp_path: Path) -> None:
    """`#` inside a token is literal, and `{url: https://…}` is read whole (`pure=True`):
    offline, all it breaks is that its commit is not got."""
    text = f"""\
spec_version: "0.1.0"
analyses: {{up: {{url: https://example.org/up.git, commit: "{"0" * 40}"}}}}
outputs:
  result:
    type: metric
    format: json
    inputs: [up.output1#u1]  # a comment
    recipe:
      command: python make.py '{{inputs.up.output1#u1}}' '{{output}}'
"""
    report = api.validate(analysis(git_init(tmp_path / "repo"), text), offline=True)
    assert pairs(report) == [("REMOTE_UNREACHABLE", "/analyses/up")]


def test_a_pattern_ends_where_the_value_ends(tmp_path: Path) -> None:
    """A block scalar ends in a line break, which a pattern's `$` doesn't match before
    (ECMA-262): `format: |` gives "json\\n", which breaks INVALID_VALUE."""
    text = MINIMAL.replace("format: json", "format: |\n      json")
    report = checked_in_repository(tmp_path, text)
    assert pairs(report) == [("INVALID_VALUE", "/outputs/result/format")]


# --- Where a schema error is reported ---


def test_an_error_on_a_key_is_at_its_map_naming_the_key(tmp_path: Path) -> None:
    report = checked_in_repository(tmp_path, MINIMAL.replace("  result:", "  re.sult:"))
    (diagnostic,) = report.diagnostics
    assert (diagnostic.code, diagnostic.location.pointer) == ("INVALID_ID", "/outputs")
    assert diagnostic.location.key == "re.sult"
    assert (diagnostic.location.line, diagnostic.location.column) == (3, 3)


def test_an_unknown_field_is_at_its_object_naming_the_field(tmp_path: Path) -> None:
    text = MINIMAL.replace("    type: metric", "    from: x\n    type: metric") + "id: x\n"
    report = checked_in_repository(tmp_path, text)
    found = [
        (d.code, d.location.pointer, d.location.key, d.location.line) for d in report.diagnostics
    ]
    assert found == [
        ("UNKNOWN_FIELD", "/outputs/result", "from", 4),
        ("UNKNOWN_FIELD", "", "id", 9),
    ]


def test_a_map_that_lacks_two_fields_is_one_missing_field(tmp_path: Path) -> None:
    """jsonschema gives an error per missing field; the map gets one diagnostic naming both."""
    text = MINIMAL.split("    format:")[0]
    report = checked_in_repository(tmp_path, text)
    assert pairs(report) == [("MISSING_FIELD", "/outputs/result")]
    assert "`format`, `recipe`" in report.diagnostics[0].message


def test_a_value_is_placed_at_its_line_and_column(tmp_path: Path) -> None:
    report = checked_in_repository(tmp_path, MINIMAL.replace("type: metric", "type: plot"))
    (diagnostic,) = report.diagnostics
    assert (diagnostic.code, diagnostic.location.pointer) == (
        "INVALID_VALUE",
        "/outputs/result/type",
    )
    assert (diagnostic.location.line, diagnostic.location.column) == (4, 11)


# --- The report ---


def test_unchecked_lists_the_validator_codes_this_build_doesnt_check(tmp_path: Path) -> None:
    """Every validator code of rules.json, in its order, but those the build's checks declare."""
    catalogue = Catalogue.load()
    checked = validate.CODES | contract.CODES | rules.CODES
    expected = [code for code in catalogue.codes("validator") if code not in checked]
    report = api.validate(analysis(git_init(tmp_path)))
    assert list(report.unchecked) == expected
    assert "UNSUPPORTED_SPEC_VERSION" not in report.unchecked
    assert "UNRESOLVED_ADDRESS" not in report.unchecked


def test_the_report_as_json(outside: Path) -> None:
    document = json.loads(json.dumps(api.validate(analysis(outside)).to_json()))
    # Every field under its name, a location's missing ones left out, never null.
    assert document == {
        "root": "astra.yaml",
        "valid": False,
        "diagnostics": [
            {
                "code": "NOT_IN_REPOSITORY",
                "level": "error",
                "message": document["diagnostics"][0]["message"],
                "location": {"file": "astra.yaml", "pointer": ""},
                "related": [],
            }
        ],
        "unchecked": list(validate.unchecked(Catalogue.load())),
        "schema_version": "astra-tools.validation-report.v1",
    }


def test_a_folder_without_an_astra_yaml_is_no_analysis(tmp_path: Path) -> None:
    with pytest.raises(api.NoAnalysisError, match="no astra.yaml"):
        api.validate(git_init(tmp_path))
    (tmp_path / "astra.yaml").mkdir()
    with pytest.raises(api.NoAnalysisError, match="no astra.yaml"):
        api.validate(tmp_path)
    with pytest.raises(api.NoAnalysisError, match="isn't a folder"):
        api.validate(tmp_path / "missing")


def test_a_symlinked_astra_yaml_is_no_analysis(tmp_path: Path) -> None:
    """A symlink is never followed."""
    (git_init(tmp_path) / "elsewhere.yaml").write_text(MINIMAL)
    (tmp_path / "astra.yaml").symlink_to("elsewhere.yaml")
    with pytest.raises(api.NoAnalysisError, match="no astra.yaml"):
        api.validate(tmp_path)


# --- astra-spec's examples, and a worked example ---


EXAMPLES = sorted(path.parent for path in (SPEC / "examples").glob("**/astra.yaml"))


def test_the_examples_are_found() -> None:
    assert len(EXAMPLES) == 4


@pytest.fixture(scope="module")
def examples(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """astra-spec's `examples/`, each committed in a repository of its own, whose top it is.
    They read no input file, so there is none to write."""
    top = tmp_path_factory.mktemp("examples")
    shutil.copytree(SPEC / "examples", top / "examples")
    for example in (top / "examples").iterdir():
        if example.is_dir():
            repository(example, {})
    return top


@pytest.mark.parametrize("folder", EXAMPLES, ids=lambda path: path.relative_to(SPEC).as_posix())
def test_an_example_reports_no_problems(examples: Path, folder: Path) -> None:
    """No problems, and no rule left unchecked."""
    report = api.validate(examples / folder.relative_to(SPEC))
    assert (report.diagnostics, report.unchecked) == ((), ())


WORKED_EXAMPLE = """\
spec_version: "0.1.0"
label: Example analysis

inputs:
  input1:
    path: data/input1.csv

decisions:
  decision1:
    rationale: Both are reasonable, and they may give different results.
    options:
      a: {}
      b: {}

outputs:
  output1:
    type: metric
    format: json
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: >-
        python src/output1.py '{inputs.input1}' '{decisions.decision1}'
        '{output}'
  output2:
    type: table
    format: csv
    inputs: [output1#u1, output1#u2]
    recipe:
      command: >-
        python src/output2.py '{inputs.output1#u1}' '{inputs.output1#u2}'
        '{output}'

universes:
  u1:
    decisions: {decision1: a}
  u2:
    decisions: {decision1: b}

findings:
  insight1:
    claim: Options a and b of decision1 give different results.
    evidence:
      - artifact: output2
"""


def test_the_worked_example_reports_no_problems(tmp_path: Path) -> None:
    """The worked example, whose pins `output1#u1` need no quotes, with its input file
    committed."""
    files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1,2\n"}
    assert api.validate(repository(tmp_path, files)).diagnostics == ()
