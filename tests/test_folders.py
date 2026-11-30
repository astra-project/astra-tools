"""The folders that lead to analyses, and the names that collide: `INVALID_ANALYSIS_FOLDER`,
`RESERVED_PATH` for a declaration's `path` and for an address, and `AMBIGUOUS_ID` for the keys
of one map, for the folders of one folder, and for an alias that hides a folder. Only what
leads to an analysis of the stack is judged: every `astra.yaml` that folder names can address
from the top of the repository is one, whether or not anything refers to it."""

from __future__ import annotations

from pathlib import Path

import pytest

from astra import api
from tests.conftest import MINIMAL, git, head, repository

STAGE = """\
spec_version: "0.1.0"
outputs:
  value:
    type: data
    format: txt
    recipe:
      command: echo sample > '{output}'
"""


def reading(*inputs: str, analyses: str = "{}") -> str:
    """A root whose output reads `inputs`, and which declares `analyses` (a flow map)."""
    reads = f"    inputs: [{', '.join(inputs)}]\n" if inputs else ""
    return MINIMAL.replace("    recipe:", reads + "    recipe:") + f"analyses: {analyses}\n"


def found(report: api.ValidationReport, *codes: str) -> list[tuple[str, str, str, str | None]]:
    return [
        (d.code, d.location.file, d.location.pointer, d.location.key)
        for d in report.diagnostics
        if d.code in codes
    ]


# --- INVALID_ANALYSIS_FOLDER ---


def test_a_folder_on_the_way_to_an_analysis_is_named_by_an_id(tmp_path: Path) -> None:
    """A folder that holds the analysis, and one that only groups analyses above it: an alias
    reaches the analysis, but its address from the root has no component for `model.fit` or
    `Raw Data`. Reported in the file of each analysis the folder leads to."""
    files = {
        "astra.yaml": reading(
            analyses="{fit: {path: stages/model.fit}, raw: {path: 'Raw Data/clean'}}"
        ),
        "stages/model.fit/astra.yaml": STAGE,
        "Raw Data/clean/astra.yaml": STAGE,
    }
    report = api.validate(repository(tmp_path, files))
    assert not report.valid
    assert found(report, "INVALID_ANALYSIS_FOLDER") == [
        ("INVALID_ANALYSIS_FOLDER", "Raw Data/clean/astra.yaml", "", None),
        ("INVALID_ANALYSIS_FOLDER", "stages/model.fit/astra.yaml", "", None),
    ]
    messages = [d.message for d in report.diagnostics]
    assert "`Raw Data` isn't an id" in messages[0] and "`model.fit` isn't an id" in messages[1]


def test_ids_need_not_be_in_snake_case_and_other_folders_arent_judged(tmp_path: Path) -> None:
    """Digits, capitals and hyphens are an id's, anywhere but a leading hyphen; and a folder
    that leads to no analysis of the stack is named as it likes. No address goes through
    `model.fit`, and nothing declares what is below it: its `astra.yaml` is outside the stack,
    and its content nothing reads."""
    files = {
        "astra.yaml": reading("data-stages.2MASS.value"),
        "data-stages/2MASS/astra.yaml": STAGE,
        "stages/model.fit/astra.yaml": STAGE + "unfinished: true\n",
        "Raw Data/x.csv": "1\n",
    }
    assert api.validate(repository(tmp_path, files)).diagnostics == ()


def test_a_folder_that_names_can_address_is_read_whether_or_not_anything_refers_to_it(
    tmp_path: Path,
) -> None:
    """Every `astra.yaml` that folder names lead to from the top is part of the analysis: the
    one of `stages/inner`, which nothing declares and no address names, breaks a schema rule
    there. The ones below a folder that is no id, inside an analysis's `results/`, and in a
    submodule nothing names stay outside, whatever they hold."""
    draft = STAGE + "unfinished: true\n"
    library = repository(tmp_path / "library", {"astra.yaml": draft})
    files = {
        "astra.yaml": reading(),
        "stages/inner/astra.yaml": draft,
        "stages/model.fit/astra.yaml": draft,
        ".drafts/stage/astra.yaml": draft,
        "results/kept/astra.yaml": draft,
        "stages/inner/RESULTS/kept/astra.yaml": draft,
    }
    top = repository(tmp_path / "top", files)
    git(top, "submodule", "--quiet", "add", str(library), "module")
    report = api.validate(repository(top, {}))
    assert [(d.code, d.location.file, d.location.key) for d in report.diagnostics] == [
        ("UNKNOWN_FIELD", "stages/inner/astra.yaml", "unfinished")
    ]


def test_a_submodules_mount_point_is_named_by_an_id(tmp_path: Path) -> None:
    """The folders on the way to the gitlink, in the repository that holds it: reported where
    the stack goes through it. Inside the submodule, its own folders are judged."""
    library = repository(tmp_path / "library", {"astra.yaml": STAGE})
    text = reading(analyses="{lib: {path: 'third party/lib'}}")
    top = repository(tmp_path / "top", {"astra.yaml": text})
    git(top, "submodule", "--quiet", "add", str(library), "third party/lib")
    report = api.validate(repository(top, {}))
    assert found(report, "INVALID_ANALYSIS_FOLDER") == [
        ("INVALID_ANALYSIS_FOLDER", "astra.yaml", "/analyses/lib", None)
    ]


# --- RESERVED_PATH ---


def test_no_declaration_and_no_address_leads_into_a_runners_folder(tmp_path: Path) -> None:
    """A declaration's `path` inside an analysis's `results/`, under any case, and an address
    through it by its name. Below a folder that holds no analysis, `results` is a folder like
    another."""
    files = {
        "astra.yaml": reading(
            "Results.stage.value",
            "group.results.value",
            analyses="{kept: {path: results/kept}, deep: {path: sub/RESULTS/x}}",
        ),
        "Results/stage/astra.yaml": STAGE,
        "results/kept/astra.yaml": STAGE,
        "sub/astra.yaml": STAGE,
        "sub/RESULTS/x/astra.yaml": STAGE,
        "group/results/astra.yaml": STAGE,
    }
    report = api.validate(repository(tmp_path, files))
    assert found(report, "RESERVED_PATH", "UNRESOLVED_ADDRESS") == [
        ("RESERVED_PATH", "astra.yaml", "/outputs/result/inputs/0", None),
        ("RESERVED_PATH", "astra.yaml", "/analyses/kept/path", None),
        ("RESERVED_PATH", "astra.yaml", "/analyses/deep/path", None),
    ]


# --- AMBIGUOUS_ID: the keys of one map ---


COLLIDING = """\
spec_version: "0.1.0"
analyses:
  stage: {path: stage}
  Stage: {path: stage}
inputs:
  Sample: {path: data/sample.csv}
decisions:
  band:
    options: {mV: {}, MV: {}}
  Band:
    options: {a: {}}
outputs:
  Fit:
    type: metric
    format: json
    decisions: [band]
    recipe:
      command: python make.py '{decisions.band}' '{output}'
  fit:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  sample:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  choice:
    switch: band
    cases: {mV: Fit, mv: fit}
universes:
  dr2: {decisions: {band: mV}}
  DR2: {decisions: {band: mV}}
"""


def test_keys_of_one_map_differ_by_more_than_the_case_of_their_letters(tmp_path: Path) -> None:
    """Elements *collide*: in every map, a decision's options and a switch's cases included,
    and across an analysis's inputs and outputs, which share their ids. Reported at each key
    after the first, with the first as a related place."""
    files = {"astra.yaml": COLLIDING, "stage/astra.yaml": STAGE, "data/sample.csv": "1\n"}
    report = api.validate(repository(tmp_path, files))
    assert found(report, "AMBIGUOUS_ID") == [
        ("AMBIGUOUS_ID", "astra.yaml", "/analyses", "Stage"),
        ("AMBIGUOUS_ID", "astra.yaml", "/decisions/band/options", "MV"),
        ("AMBIGUOUS_ID", "astra.yaml", "/decisions", "Band"),
        ("AMBIGUOUS_ID", "astra.yaml", "/outputs", "fit"),
        ("AMBIGUOUS_ID", "astra.yaml", "/outputs", "sample"),
        ("AMBIGUOUS_ID", "astra.yaml", "/outputs/choice/cases", "mv"),
        ("AMBIGUOUS_ID", "astra.yaml", "/universes", "DR2"),
    ]
    shared = next(d for d in report.diagnostics if d.location.key == "sample")
    assert [(r.pointer, r.key) for r in shared.related] == [("/inputs", "Sample")]


def test_a_reference_uses_the_exact_spelling_of_an_id(tmp_path: Path) -> None:
    """Ids are case-sensitive: `Fit` and `fit` collide, but `fit` never names `Fit`."""
    text = STAGE.replace("  value:", "  Value:") + (
        "  reader:\n    type: data\n    format: txt\n    inputs: [value]\n"
        "    recipe:\n      command: cat {inputs} > '{output}'\n"
    )
    report = api.validate(repository(tmp_path, {"astra.yaml": text}))
    assert found(report, "UNRESOLVED_ADDRESS", "AMBIGUOUS_ID") == [
        ("UNRESOLVED_ADDRESS", "astra.yaml", "/outputs/reader/inputs/0", None)
    ]


# --- AMBIGUOUS_ID: folders ---


def test_folders_of_one_folder_that_lead_to_analyses_differ_by_more_than_case(
    tmp_path: Path,
) -> None:
    """Judged in a commit's tree, which holds both spellings whatever the file system does:
    `stages/Fit` and `stages/fit` both lead to analyses, and each is reported with the other as
    a related place; `other/Fit`, in another folder, collides with neither."""
    top = repository(tmp_path, {"astra.yaml": reading()})
    (top / "stage.yaml").write_text(STAGE, encoding="utf-8")
    blob = git(top, "hash-object", "-w", "stage.yaml").strip()
    (top / "stage.yaml").unlink()
    for path in ("stages/Fit/one", "stages/fit/two", "other/Fit"):
        info = f"100644,{blob},{path}/astra.yaml"
        git(top, "-c", "core.ignoreCase=false", "update-index", "--add", "--cacheinfo", info)
    aliases = "{one: {path: stages/Fit/one}, two: {path: stages/fit/two}, three: {path: other/Fit}}"
    (top / "astra.yaml").write_text(reading(analyses=aliases), encoding="utf-8")
    git(top, "add", "astra.yaml")  # the index alone holds the stages: no file is on disk
    git(top, "commit", "--quiet", "--no-verify", "--message", "stages")
    before = f"{{before: {{path: ., commit: {head(top)}}}}}"
    git(top, "rm", "--quiet", "--cached", "-r", "stages", "other")
    repository(top, {"astra.yaml": reading(analyses=before)})
    report = api.validate(top)
    assert [(code, file) for code, file, _, _ in found(report, "AMBIGUOUS_ID")] == [
        ("AMBIGUOUS_ID", "stages/Fit/one/astra.yaml"),
        ("AMBIGUOUS_ID", "stages/fit/two/astra.yaml"),
    ]
    first = next(d for d in report.diagnostics if d.code == "AMBIGUOUS_ID")
    assert first.location.commit is not None
    assert [r.file for r in first.related] == ["stages/fit/two/astra.yaml"]
    assert found(report, "DECLARED_ANALYSIS_INVALID") == [
        ("DECLARED_ANALYSIS_INVALID", "astra.yaml", "/analyses/before", None)
    ]


@pytest.mark.parametrize(
    ("analyses", "hidden"),
    [
        ("{Stages: {path: other}}", ["Stages"]),  # a folder that only leads to an analysis
        ("{other: {path: stages/inner}}", ["other"]),  # one that holds an analysis
        ("{other: {path: other}}", []),  # the alias is that very folder
        ("{Other: {path: other}}", []),  # under another case, too
        ("{notes: {path: other}}", []),  # a folder that leads to no analysis
        ("{RESULTS: {path: other}}", []),  # a runner's folder, which no address goes into
    ],
)
def test_an_alias_hides_no_folder_that_leads_to_an_analysis(
    tmp_path: Path, analyses: str, hidden: list[str]
) -> None:
    """An alias and a child folder whose names collide name one folder of one tree, or the
    folder leads to no analysis: `notes` holds only a file, `notes/model.fit` is reached by no
    name, and what `results` holds is a runner's."""
    files = {
        "astra.yaml": reading(analyses=analyses),
        "other/astra.yaml": STAGE,
        "stages/inner/astra.yaml": STAGE,
        "notes/x.txt": "nothing here\n",
        "notes/model.fit/astra.yaml": STAGE,
        "results/kept/astra.yaml": STAGE,
    }
    report = api.validate(repository(tmp_path, files))
    assert report.diagnostics == tuple(d for d in report.diagnostics if d.code == "AMBIGUOUS_ID")
    assert found(report, "AMBIGUOUS_ID") == [
        ("AMBIGUOUS_ID", "astra.yaml", "/analyses", id_) for id_ in hidden
    ]


def test_an_alias_at_a_commit_hides_the_folder_of_its_name_in_the_working_tree(
    tmp_path: Path,
) -> None:
    """A tree read at a commit and the working tree are two targets: `stage`, the repository
    at an earlier commit, and the folder `stage`, read as the root is."""
    top = repository(tmp_path, {"astra.yaml": reading(), "stage/astra.yaml": STAGE})
    alias = f"{{stage: {{path: ., commit: {head(top)}}}}}"
    report = api.validate(repository(top, {"astra.yaml": reading(analyses=alias)}))
    assert found(report, "AMBIGUOUS_ID") == [("AMBIGUOUS_ID", "astra.yaml", "/analyses", "stage")]


# --- a submodule, read where its gitlink records it ---


def test_a_path_into_a_submodule_is_judged_at_the_commit_its_gitlink_records(
    tmp_path: Path,
) -> None:
    """A declaration into the `results/` of a submodule's analysis breaks RESERVED_PATH whether
    the submodule is checked out or not: the analysis whose folder it is is the one the commit
    holds, not what the working tree shows of it."""
    library = repository(
        tmp_path / "library", {"astra.yaml": STAGE, "results/kept/astra.yaml": STAGE}
    )
    text = reading("kept.value", analyses="{kept: {path: module/results/kept}}")
    top = repository(tmp_path / "top", {"astra.yaml": text})
    git(top, "submodule", "--quiet", "add", str(library), "module")
    repository(top, {})
    expected = [("RESERVED_PATH", "astra.yaml", "/analyses/kept/path", None)]
    assert found(api.validate(top), "RESERVED_PATH") == expected
    git(top, "submodule", "--quiet", "deinit", "--force", "module")
    assert found(api.validate(top), "RESERVED_PATH") == expected


def test_an_alias_hides_a_committed_gitlink_whatever_the_working_tree_holds(
    tmp_path: Path,
) -> None:
    """The folder `module` is HEAD's gitlink: an alias `module` for another repository hides
    it with its checkout there, deinitialised, or removed from the working tree."""
    library = repository(tmp_path / "library", {"astra.yaml": STAGE})
    other = repository(tmp_path / "other", {"astra.yaml": STAGE})
    alias = f"{{module: {{url: '{other.as_uri()}', commit: '{head(other)}'}}}}"
    top = repository(tmp_path / "top", {"astra.yaml": reading("module.value", analyses=alias)})
    git(top, "submodule", "--quiet", "add", str(library), "module")
    repository(top, {})
    expected = [("AMBIGUOUS_ID", "astra.yaml", "/analyses", "module")]
    assert found(api.validate(top), "AMBIGUOUS_ID") == expected
    git(top, "submodule", "--quiet", "deinit", "--force", "module")
    (top / "module").rmdir()
    assert found(api.validate(top), "AMBIGUOUS_ID") == expected
