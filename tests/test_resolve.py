"""The resolved analysis (`api.resolve`): its analyses under their keys, each element under its
ref, each universe's selection and what each evidence cites; the results in scope, each after
what it reads, with its id, where it is kept, what each entry reads and its command as it runs;
the results that aren't built from the working tree alone, which have no command; what the
model notes; and the model as JSON.

The stacks are a worked example; astra-spec's `examples/iris_pipeline`; the specification's
`stage`, whose results are kept in its own folder; `output5` reading `subanalysis` and
`upstream`, a remote, in three universes, where `upstream`'s own `v1` selects for its `inner`,
with an output of every placeholder; a sub-analysis that is asked for, whose paths climb out of
its folder; sub-analyses nothing refers to, whose outputs are in scope all the same; `inner`
read through an alias and through its folders; a folder that only groups analyses; analyses
read at a commit, by a declaration of the top of a repository, a gitlink and a folder's name
below either, and one recorded before results were kept beside their outputs; an analysis with
every optional field and one with none; and one with each note a stack read as the root is can
have.
"""

from __future__ import annotations

import json
import pickle
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from astra import api
from tests.conftest import MINIMAL, analysis, by_url, git, git_init, head, repository
from tests.spec import SPEC
from tests.test_validate import WORKED_EXAMPLE


def ids(analysis: api.ResolvedAnalysis) -> list[str]:
    """Each result's id, in the order resolved."""
    return [result.id for result in analysis.results]


def kept(result: api.Result) -> tuple[str, str, str]:
    """Where a result is kept: what its record names it, its record's path and its file's."""
    return result.address, result.record_path, result.file_path


def each_after_what_it_reads(analysis: api.ResolvedAnalysis) -> bool:
    built: set[str] = set()
    for result in analysis.results:
        if any(read.result is not None and read.result not in built for read in result.inputs):
            return False
        built.add(result.id)
    return True


def by_id(analysis: api.ResolvedAnalysis) -> dict[str, api.Result]:
    return {result.id: result for result in analysis.results}


def by_key(analysis: api.ResolvedAnalysis) -> dict[str, api.Analysis]:
    return {each.key: each for each in analysis.analyses}


def declared_in(analysis: api.ResolvedAnalysis, result: api.Result) -> api.Analysis:
    """The analysis that declares `result`'s output, which the result belongs to: its recipe
    runs in that analysis's folder, and its record and bytes are kept there."""
    (found,) = [
        each
        for each in analysis.analyses
        if result.output in [output.ref for output in each.outputs]
    ]
    return found


def runs_in(analysis: api.ResolvedAnalysis, result: api.Result) -> str:
    """The folder `result`'s recipe runs in: its output's analysis's."""
    return declared_in(analysis, result).folder


def made_with(analysis: api.ResolvedAnalysis, result: api.Result) -> dict[str, str]:
    """The option `result` is made with for each decision its output lists: the model holds it
    once, as its output's `decisions`, looked up in its universe's `selection`."""
    outputs = {output.ref: output for each in analysis.analyses for output in each.outputs}
    universes = {
        universe.ref: universe for each in analysis.analyses for universe in each.universes
    }
    decisions = outputs[result.output].decisions
    if result.universe is None:
        assert decisions == ()  # an output built once lists no decisions
        return {}
    selection = universes[result.universe].selection
    return {decision: selection[decision] for decision in decisions}


def noted(analysis: api.ResolvedAnalysis, code: str) -> list[api.Diagnostic]:
    return [note for note in analysis.notes if note.code == code]


# --- The worked example ---


@pytest.fixture(scope="module")
def worked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {"astra.yaml": WORKED_EXAMPLE, "data/input1.csv": "1\n"}
    return repository(tmp_path_factory.mktemp("worked"), files)


def test_the_worked_example_has_its_three_results_in_scope_each_at_its_place(worked: Path) -> None:
    """`output1` in `u1` and in `u2`, then `output2`, which reads both, each named by its address
    from the root, with its output and universe by ref, what its record names it, its record at
    its place and its bytes at its default place, what each entry of its output's `inputs`
    reads, an input by ref or a result by id, and its command as it runs."""
    analysis = api.resolve(worked)
    assert [(r.id, r.output, r.universe, kept(r)) for r in analysis.results] == [
        (
            "output1#u1",
            "outputs.output1",
            "universes.u1",
            ("output1#u1", ".astra/records/u1/output1.json", "results/u1/output1.json"),
        ),
        (
            "output1#u2",
            "outputs.output1",
            "universes.u2",
            ("output1#u2", ".astra/records/u2/output1.json", "results/u2/output1.json"),
        ),
        (
            "output2",
            "outputs.output2",
            None,
            ("output2", ".astra/records/output2.json", "results/output2.csv"),
        ),
    ]
    assert each_after_what_it_reads(analysis)
    one, two, compared = analysis.results
    (root,) = analysis.analyses
    assert (analysis.spec_version, root.key, root.folder, root.commit) == ("0.1.0", "", ".", None)
    assert [(runs_in(analysis, r), r.commit) for r in analysis.results] == [(".", None)] * 3
    assert root.inputs == (api.Input("inputs.input1", "data/input1.csv"),)
    assert one.inputs == (api.Source("input1", input="inputs.input1"),)
    assert (
        made_with(analysis, one),
        made_with(analysis, two),
        made_with(analysis, compared),
    ) == ({"decisions.decision1": "a"}, {"decisions.decision1": "b"}, {})
    assert compared.inputs == (
        api.Source("output1#u1", result="output1#u1"),
        api.Source("output1#u2", result="output1#u2"),
    )
    assert compared.command == (
        "python src/output2.py 'results/u1/output1.json' 'results/u2/output1.json' "
        "'results/output2.csv'"
    )
    assert analysis.notes == ()


def test_the_head_is_the_commit_the_repository_is_on(tmp_path: Path) -> None:
    """HEAD's commit, on the analysis and on its status report alike, and none in a repository
    with no commit yet. It names the commit, not the files: an edit that isn't committed leaves
    it as it was."""
    folder = analysis(git_init(tmp_path))
    assert api.resolve(folder).head is None and api.status(folder).head is None
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "--message", "first")
    first = git(folder, "rev-parse", "HEAD").strip()
    assert api.resolve(folder).head == api.status(folder).head == first
    (folder / "astra.yaml").write_text(MINIMAL + "label: Edited\n")
    edited = api.resolve(folder)
    assert (edited.head, edited.analyses[0].label) == (first, "Edited")
    git(folder, "commit", "--quiet", "--all", "--message", "second")
    assert api.resolve(folder).head == api.status(folder).head != first


def test_a_result_pickles_by_itself(worked: Path) -> None:
    """A result is plain data, which a runner can hand to another process. It names
    what it reads by id, which the model's results are looked up by, so its pickle holds nothing
    of the results it reads. The whole model pickles too."""
    analysis = api.resolve(worked)
    one, two, compared = analysis.results
    for result in analysis.results:
        assert pickle.loads(pickle.dumps(result)) == result
    found = by_id(analysis)
    assert [found[read.result] for read in compared.inputs if read.result] == [one, two]
    assert one.command is not None
    assert one.command.encode() not in pickle.dumps(compared)
    assert pickle.loads(pickle.dumps(analysis)) == analysis


def test_the_worked_examples_commands_fill_in_with_what_each_result_reads(worked: Path) -> None:
    """`{decisions.decision1}` is `a` in `u1` and `b` in `u2`, `output2` reads
    the paths of both results, and `{output}` is where each result is written."""
    assert [result.command for result in api.resolve(worked).results] == [
        "python src/output1.py 'data/input1.csv' 'a' 'results/u1/output1.json'",
        "python src/output1.py 'data/input1.csv' 'b' 'results/u2/output1.json'",
        "python src/output2.py 'results/u1/output1.json' 'results/u2/output1.json' "
        "'results/output2.csv'",
    ]


def test_a_result_has_one_place_which_the_model_gives_as_its_own_fields(worked: Path) -> None:
    """A result is kept in one place (Results *place*), so the model holds its record's address
    and the two paths on the result itself, and its JSON has no list of places."""
    one = api.resolve(worked).results[0]
    assert (one.address, one.record_path, one.file_path) == (
        "output1#u1",
        ".astra/records/u1/output1.json",
        "results/u1/output1.json",
    )
    assert "places" not in one.__dataclass_fields__
    assert not hasattr(api, "Place")


# --- examples/iris_pipeline ---


IRIS = {
    "iris_data": "results/iris_data.csv",
    "comparison": "results/comparison.json",
    "split#baseline": "results/baseline/split.json",
    "split#mlp_svm": "results/mlp_svm/split.json",
    "summary#baseline": "results/baseline/summary.md",
    "summary#mlp_svm": "results/mlp_svm/summary.md",
    "classification.accuracy#baseline": "classification/results/baseline/accuracy.json",
    "classification.accuracy#mlp_svm": "classification/results/mlp_svm/accuracy.json",
    "classification.predictions#baseline": "classification/results/baseline/predictions.csv",
    "classification.predictions#mlp_svm": "classification/results/mlp_svm/predictions.csv",
    "feature_extraction.features#baseline": "feature_extraction/results/baseline/features.npy",
    "feature_extraction.features#mlp_svm": "feature_extraction/results/mlp_svm/features.npy",
    "feature_extraction.feature_plot#baseline": (
        "feature_extraction/results/baseline/feature_plot.png"
    ),
    "feature_extraction.feature_plot#mlp_svm": (
        "feature_extraction/results/mlp_svm/feature_plot.png"
    ),
}
"""The results in scope of `examples/iris_pipeline`, each with its file: the outputs of the
root and of each stage, `iris_data` and `comparison` built once and the others in each of the
root's universes. Each is kept in the folder of the stage that declares its output, under the
output's own id, in the universe's folder (RFC 0010's tree). `iris_data` is read by `split`
and, as `iris.iris_data`, by `features`; `feature_plot`, which nothing reads, is in scope as
every output of the repository is."""


@pytest.fixture(scope="module")
def iris(tmp_path_factory: pytest.TempPathFactory) -> Path:
    top = tmp_path_factory.mktemp("iris") / "pipeline"
    shutil.copytree(SPEC / "examples" / "iris_pipeline", top)
    return repository(top, {})


def test_iris_pipelines_results_are_kept_with_the_stage_that_declares_each(iris: Path) -> None:
    analysis = api.resolve(iris)
    assert {result.id: result.file_path for result in analysis.results} == IRIS
    assert each_after_what_it_reads(analysis)
    found = by_id(analysis)
    features = found["feature_extraction.features#mlp_svm"]
    assert (features.output, runs_in(analysis, features), kept(features)) == (
        "feature_extraction.outputs.features",
        "feature_extraction",
        (
            "features#mlp_svm",
            "feature_extraction/.astra/records/mlp_svm/features.json",
            "feature_extraction/results/mlp_svm/features.npy",
        ),
    )
    assert made_with(analysis, features) == {
        "feature_extraction.decisions.method": "mlp_encoder",
        "feature_extraction.decisions.n_components": "two",
        "decisions.random_seed": "seed_42",
    }
    predictions = found["classification.predictions#mlp_svm"]
    assert predictions.inputs == (
        api.Source(
            "iris.feature_extraction.features", result="feature_extraction.features#mlp_svm"
        ),
        api.Source("iris.split", result="split#mlp_svm"),
    )
    assert predictions.command == (
        "python src/classify.py --features ../feature_extraction/results/mlp_svm/features.npy "
        "--split ../results/mlp_svm/split.json --classifier svm "
        "--out results/mlp_svm/predictions.csv"
    )
    comparison = found["comparison"]
    assert (comparison.universe, kept(comparison)) == (
        None,
        ("comparison", ".astra/records/comparison.json", "results/comparison.json"),
    )


def test_iris_pipelines_stages_are_known_by_their_folders(iris: Path) -> None:
    """The root declares no stage: each is addressed by its folder's name, which is its key.
    Each stage's `iris: {path: ..}` is an alias for the root, whose key is ""; `classification`
    reaches its sibling through it, as `iris.feature_extraction`, which is that one analysis.
    Only the root has universes."""
    analysis = api.resolve(iris)
    assert [(each.key, each.folder, dict(each.declares)) for each in analysis.analyses] == [
        ("", ".", {}),
        ("classification", "classification", {"iris": ""}),
        ("feature_extraction", "feature_extraction", {"iris": ""}),
    ]
    assert [[universe.ref for universe in each.universes] for each in analysis.analyses] == [
        ["universes.baseline", "universes.mlp_svm"],
        [],
        [],
    ]


# --- the specification's stage: a result is kept with its output ---


SPEC_ROOT = """\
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
    inputs: [input1, stage.output3]
    decisions: [decision1, stage.decision2]
    recipe:
      command: >-
        python src/output1.py {inputs} {decisions.decision1} {decisions.stage.decision2}
        {output}
  output2:
    type: table
    format: csv
    inputs: [output1#u1, output1#u2]
    recipe:
      command: python src/output2.py {inputs} {output}
universes:
  u1:
    decisions: {decision1: b, stage.decision2: b}
  u2:
    derived_from: u1
    decisions: {decision1: a}
"""
"""The specification's `analysis`, without its switch and its `upstream`: it declares nothing,
and reads `stage` by its folder's name."""

SPEC_STAGE = """\
spec_version: "0.1.0"
inputs:
  input2: {path: data/input2.csv}
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  output3:
    type: data
    format: csv
    inputs: [input2]
    decisions: [decision2]
    recipe:
      command: python src/output3.py {inputs.input2} {decisions.decision2} {output}
"""
"""The specification's `analysis/stage/astra.yaml`."""

SPEC_FILES = {
    "astra.yaml": SPEC_ROOT,
    "data/input1.csv": "1\n",
    "stage/astra.yaml": SPEC_STAGE,
    "stage/data/input2.csv": "2\n",
}


@pytest.fixture(scope="module")
def staged(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return repository(tmp_path_factory.mktemp("staged"), SPEC_FILES)


def test_a_result_is_kept_in_the_folder_of_the_analysis_that_declares_its_output(
    staged: Path,
) -> None:
    """Results *place*: the specification's table. The root's results are in its own
    `.astra/records/` and `results/`, and `stage.output3`'s in `stage`'s, under the output's own
    id; the universe is the root's, which is the only analysis that has any. The record names
    the output's local id, and the result's id is its address from the root."""
    analysis = api.resolve(staged)
    assert {result.id: kept(result) for result in analysis.results} == {
        "output2": ("output2", ".astra/records/output2.json", "results/output2.csv"),
        "output1#u1": ("output1#u1", ".astra/records/u1/output1.json", "results/u1/output1.json"),
        "output1#u2": ("output1#u2", ".astra/records/u2/output1.json", "results/u2/output1.json"),
        "stage.output3#u1": (
            "output3#u1",
            "stage/.astra/records/u1/output3.json",
            "stage/results/u1/output3.csv",
        ),
        "stage.output3#u2": (
            "output3#u2",
            "stage/.astra/records/u2/output3.json",
            "stage/results/u2/output3.csv",
        ),
    }
    built = by_id(analysis)["stage.output3#u1"]
    assert (built.output, built.universe, built.commit) == (
        "stage.outputs.output3",
        "universes.u1",
        None,
    )
    assert declared_in(analysis, built).key == "stage"
    assert [(each.key, [u.ref for u in each.universes]) for each in analysis.analyses] == [
        ("", ["universes.u1", "universes.u2"]),
        ("stage", []),
    ]


def test_a_sub_analysiss_recipe_runs_and_writes_in_its_own_folder(staged: Path) -> None:
    """Results: in `u1` `output3`'s command can be run as `python src/output3.py data/input2.csv
    b results/u1/output3.csv` from `analysis/stage/`. Its reader's command, run from the root's
    folder, reads it in `stage/results/`."""
    analysis = api.resolve(staged)
    found = by_id(analysis)
    built = found["stage.output3#u1"]
    assert (runs_in(analysis, built), built.command) == (
        "stage",
        "python src/output3.py data/input2.csv b results/u1/output3.csv",
    )
    assert built.inputs == (api.Source("input2", input="stage.inputs.input2"),)
    assert by_key(analysis)["stage"].inputs == (
        api.Input("stage.inputs.input2", "stage/data/input2.csv"),
    )
    assert found["output1#u1"].inputs == (
        api.Source("input1", input="inputs.input1"),
        api.Source("stage.output3", result="stage.output3#u1"),
    )
    assert found["output1#u1"].command == (
        "python src/output1.py data/input1.csv stage/results/u1/output3.csv b b "
        "results/u1/output1.json"
    )
    assert made_with(analysis, found["output1#u2"]) == {
        "decisions.decision1": "a",
        "stage.decisions.decision2": "b",
    }


def test_the_results_are_the_roots_whichever_analysis_is_asked_for(staged: Path) -> None:
    """Results *results in scope*: they start at the root of the repository. Asked for
    `stage`, `resolve` gives the same analyses and results, under the same keys, refs and ids,
    with each path from `stage`'s folder: its own results in `results/`, and the root's above
    it. A command gives its paths from the folder its recipe runs in, so it is the same."""
    from_root, from_stage = api.resolve(staged), api.resolve(staged / "stage")
    assert [(each.key, each.folder) for each in from_stage.analyses] == [("", ".."), ("stage", ".")]
    assert [(each.key, each.folder) for each in from_root.analyses] == [
        ("", "."),
        ("stage", "stage"),
    ]
    assert ids(from_stage) == ids(from_root)
    assert [(r.output, r.universe, r.address, r.inputs, r.command) for r in from_stage.results] == [
        (r.output, r.universe, r.address, r.inputs, r.command) for r in from_root.results
    ]
    found = by_id(from_stage)
    assert kept(found["stage.output3#u1"]) == (
        "output3#u1",
        ".astra/records/u1/output3.json",
        "results/u1/output3.csv",
    )
    assert kept(found["output1#u1"]) == (
        "output1#u1",
        "../.astra/records/u1/output1.json",
        "../results/u1/output1.json",
    )
    assert by_key(from_stage)[""].inputs == (api.Input("inputs.input1", "../data/input1.csv"),)
    assert by_key(from_stage)["stage"].inputs == (
        api.Input("stage.inputs.input2", "data/input2.csv"),
    )
    assert from_stage.analyses[0].universes == from_root.analyses[0].universes


# --- output5, inner.output2, and the placeholders ---


SUBANALYSIS = """\
spec_version: "0.1.0"
analyses:
  inner: {path: inner}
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
    decisions: [decision1, inner.decision2]
    recipe:
      command: >-
        python src/unread.py '{decisions.decision1}' '{decisions.inner.decision2}' '{output}'
"""
"""`subanalysis`, which gives `inner`, the folder below it, an alias of its own name, and has an
output nothing reads, made with `inner`'s decision, which each universe of its repository's
root selects for all the same."""

INNERMOST = """\
spec_version: "0.1.0"
inputs:
  input2: {path: data/input2.csv}
decisions:
  decision2:
    options: {a: {}, b: {}}
outputs:
  output2:
    type: metric
    format: json
    inputs: [input2]
    decisions: [decision2]
    recipe:
      command: python src/output2.py '{inputs.input2}' '{decisions.decision2}' '{output}'
"""
"""`subanalysis`'s `inner`."""

UPSTREAM = {
    "astra.yaml": SUBANALYSIS
    + """\
universes:
  u1:
    decisions: {decision1: a, inner.decision2: b}
  v1:
    decisions: {decision1: b, inner.decision2: a}
""",
    "data/input1.csv": "2\n",
    "inner/astra.yaml": INNERMOST,
    "inner/data/input2.csv": "3\n",
}
"""The files of `upstream`, a repository of its own: `subanalysis` at its top, where it is a
root, whose own universes select `inner`'s decision, which its `unread` uses."""

PIN_ROOT = """\
spec_version: "0.1.0"
analyses:
  upstream: %s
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
  output5:
    type: table
    format: csv
    inputs:
      - subanalysis.output1#u1               # the root's u1
      - upstream.output1#upstream_u1         # upstream's own u1, imported
      - upstream.output1#v1                  # upstream's own v1
      - upstream.inner.output2#upstream_v1   # inner's output2, as built in upstream's v1
    recipe:
      command: python make.py '{output}'
  output3:
    type: table
    format: csv
    inputs: [input1, subanalysis.output1, output1#u1]
    decisions: [subanalysis.decision1]
    recipe:
      command: >-
        python make.py {{x}} '{inputs.input1}' '{inputs.subanalysis.output1}'
        '{inputs.output1#u1}' '{decisions.subanalysis.decision1}' {inputs} '{output}' }}
universes:
  u1:
    decisions: {decision1: a, subanalysis.decision1: a, subanalysis.inner.decision2: a}
  u2:
    decisions: {decision1: b, subanalysis.decision1: b, subanalysis.inner.decision2: b}
  upstream_u1: {analysis: upstream, universe: u1}
  upstream_v1: {analysis: upstream, universe: v1}
findings:
  insight1:
    claim: The decision of subanalysis changes its output.
    evidence: [{artifact: subanalysis.output1}]
"""
"""The root, which reads `subanalysis` by its folder's name and `upstream` by its alias, with
`output5`, `output3`, an output of every placeholder, the entries with dots and `#`, `{{` and
`}}`, and a finding citing `subanalysis.output1` without a pin; `%s` is `upstream`'s declaration
(`by_url`)."""

PINNING = {
    "data/input1.csv": "1\n",
    "subanalysis/astra.yaml": SUBANALYSIS,
    "subanalysis/data/input1.csv": "2\n",
    "subanalysis/inner/astra.yaml": INNERMOST,
    "subanalysis/inner/data/input2.csv": "3\n",
}
"""The files of the stack whose root is `PIN_ROOT`, but the root's own."""


@pytest.fixture(scope="module")
def pinning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    upstream = by_url(tmp_path_factory.mktemp("upstream"), UPSTREAM)
    files = {**PINNING, "astra.yaml": PIN_ROOT % upstream}
    return repository(tmp_path_factory.mktemp("pinning"), files)


def test_output5s_four_pins_read_four_results_each_in_its_outputs_folder(pinning: Path) -> None:
    """`subanalysis.output1#u1` reads the result in `subanalysis`'s folder, built in the root's
    `u1`; `upstream.output1#upstream_u1` and `#v1` read `upstream`'s own, in its tree at its
    commit, under its universes' own ids; `upstream.inner.output2#upstream_v1` reads `inner`'s
    `output2` as built in `upstream`'s `v1`, kept in `inner`'s folder there. Each of
    `upstream`'s is a result from a commit, with no command. A result's id is its address from
    the root: its output's analysis's key, its output's id, and its universe's own id. Every
    output of the repository is in scope, `subanalysis`'s `unread` and `inner`'s `output2`,
    which nothing reads, with the rest; of `upstream`, another repository, only what is read."""
    analysis = api.resolve(pinning)
    assert set(ids(analysis)) == {
        "output1#u1",
        "output1#u2",
        "output3#u1",
        "output3#u2",
        "output5",
        "subanalysis.output1#u1",
        "subanalysis.output1#u2",
        "subanalysis.unread#u1",
        "subanalysis.unread#u2",
        "subanalysis.inner.output2#u1",
        "subanalysis.inner.output2#u2",
        "upstream.output1#u1",
        "upstream.output1#v1",
        "upstream.inner.output2#v1",
    }
    assert each_after_what_it_reads(analysis)
    found = by_id(analysis)
    output5 = found["output5"]
    assert output5.inputs == (
        api.Source("subanalysis.output1#u1", result="subanalysis.output1#u1"),
        api.Source("upstream.output1#upstream_u1", result="upstream.output1#u1"),
        api.Source("upstream.output1#v1", result="upstream.output1#v1"),
        api.Source("upstream.inner.output2#upstream_v1", result="upstream.inner.output2#v1"),
    )
    reads = [found[read.result] for read in output5.inputs if read.result is not None]
    assert [declared_in(analysis, result).key for result in reads] == [
        "subanalysis",
        "upstream",
        "upstream",
        "upstream.inner",
    ]
    assert [kept(result) for result in reads] == [
        (
            "output1#u1",
            "subanalysis/.astra/records/u1/output1.json",
            "subanalysis/results/u1/output1.json",
        ),
        ("output1#u1", ".astra/records/u1/output1.json", "results/u1/output1.json"),
        ("output1#v1", ".astra/records/v1/output1.json", "results/v1/output1.json"),
        ("output2#v1", "inner/.astra/records/v1/output2.json", "inner/results/v1/output2.json"),
    ]
    at = by_key(analysis)["upstream"].commit
    assert at is not None and at.repository is not None
    assert [result.commit for result in reads] == [None, at, at, at]
    inner = reads[3]
    assert (inner.output, inner.universe) == (
        "upstream.inner.outputs.output2",
        "upstream.universes.v1",
    )
    assert (runs_in(analysis, inner), made_with(analysis, inner)) == (
        "inner",
        {"upstream.inner.decisions.decision2": "a"},
    )
    assert [result.command for result in reads[1:]] == [None, None, None]
    assert output5.command is None  # it reads files at a commit


def test_each_placeholder_is_filled_with_what_its_result_gives(pinning: Path) -> None:
    """`{{` and `}}` are literal braces; `{inputs.<entry>}`, for entries with dots and `#`, the path
    of what the entry reads; `{decisions.<entry>}` the option selected; `{inputs}` every entry's
    path in order; `{output}` where the result is written; each verbatim."""
    found = by_id(api.resolve(pinning))
    template = (
        "python make.py {x} '%(input1)s' '%(sub)s' '%(pinned)s' '%(option)s' "
        "%(input1)s %(sub)s %(pinned)s '%(output)s' }"
    )
    relative = {"input1": "data/input1.csv", "pinned": "results/u1/output1.json"}
    assert found["output3#u1"].command == template % {
        **relative,
        "sub": "subanalysis/results/u1/output1.json",
        "option": "a",
        "output": "results/u1/output3.csv",
    }
    assert found["output3#u2"].command == template % {
        **relative,
        "sub": "subanalysis/results/u2/output1.json",
        "option": "b",
        "output": "results/u2/output3.csv",
    }


def test_each_element_has_a_ref_under_its_analysiss_key(pinning: Path) -> None:
    """A ref is the key of the element's analysis, the collection its file writes it in, and
    its id, and names the element whichever address a file spells it by: `unread`'s
    `inner.decision2` is `subanalysis.inner.decisions.decision2`. An analysis read as the root
    is has its folders as its key, and `upstream`, read at a commit, the alias that reaches it,
    with its own `inner` after it. A repository's universes are its root's: `subanalysis`, a
    sub-analysis here, has none, and an import, which selects nothing, isn't one."""
    analysis = api.resolve(pinning)
    root, sub, inner, up, up_inner = analysis.analyses
    assert [each.key for each in analysis.analyses] == [
        "",
        "subanalysis",
        "subanalysis.inner",
        "upstream",
        "upstream.inner",
    ]
    assert [dict(each.declares) for each in analysis.analyses] == [
        {"upstream": "upstream"},
        {"inner": "subanalysis.inner"},
        {},
        {"inner": "upstream.inner"},
        {},
    ]
    assert (sub.commit, inner.commit, up.commit) == (None, None, up_inner.commit)
    assert up.commit is not None
    assert [
        [element.ref for element in collection]
        for collection in (root.inputs, root.decisions, root.outputs, root.universes, root.findings)
    ] == [
        ["inputs.input1"],
        ["decisions.decision1"],
        ["outputs.output1", "outputs.output5", "outputs.output3"],
        ["universes.u1", "universes.u2"],
        ["findings.insight1"],
    ]
    assert [
        [element.ref for element in collection]
        for collection in (sub.inputs, sub.decisions, sub.outputs, sub.universes, sub.findings)
    ] == [
        ["subanalysis.inputs.input1"],
        ["subanalysis.decisions.decision1"],
        ["subanalysis.outputs.output1", "subanalysis.outputs.unread"],
        [],
        [],
    ]
    assert [universe.ref for universe in up.universes] == [
        "upstream.universes.u1",
        "upstream.universes.v1",
    ]
    assert (inner.universes, up_inner.universes) == ((), ())
    assert {output.ref: output.decisions for output in (*root.outputs, *sub.outputs)} == {
        "outputs.output1": ("decisions.decision1",),
        "outputs.output5": (),
        "outputs.output3": ("subanalysis.decisions.decision1",),
        "subanalysis.outputs.output1": ("subanalysis.decisions.decision1",),
        "subanalysis.outputs.unread": (
            "subanalysis.decisions.decision1",
            "subanalysis.inner.decisions.decision2",
        ),
    }


def test_a_universes_selection_is_by_ref_judged_from_its_own_root(pinning: Path) -> None:
    """Each universe gives the option it selects for each decision it uses, by the decision's
    ref: the root's select `subanalysis`'s decision and `inner`'s, which `unread` and `inner`'s
    own `output2` list, outputs nothing reads; `upstream`'s own select its `inner`'s likewise.
    Every result is made with an option for each decision its output lists, found in its
    universe's selection."""
    analysis = api.resolve(pinning)
    root, up = analysis.analyses[0], by_key(analysis)["upstream"]
    assert {universe.ref: dict(universe.selection) for universe in root.universes} == {
        "universes.u1": {
            "decisions.decision1": "a",
            "subanalysis.decisions.decision1": "a",
            "subanalysis.inner.decisions.decision2": "a",
        },
        "universes.u2": {
            "decisions.decision1": "b",
            "subanalysis.decisions.decision1": "b",
            "subanalysis.inner.decisions.decision2": "b",
        },
    }
    assert {universe.ref: dict(universe.selection) for universe in up.universes} == {
        "upstream.universes.u1": {
            "upstream.decisions.decision1": "a",
            "upstream.inner.decisions.decision2": "b",
        },
        "upstream.universes.v1": {
            "upstream.decisions.decision1": "b",
            "upstream.inner.decisions.decision2": "a",
        },
    }
    assert {result.id: made_with(analysis, result) for result in analysis.results} == {
        "output1#u1": {"decisions.decision1": "a"},
        "output1#u2": {"decisions.decision1": "b"},
        "output3#u1": {"subanalysis.decisions.decision1": "a"},
        "output3#u2": {"subanalysis.decisions.decision1": "b"},
        "output5": {},
        "subanalysis.output1#u1": {"subanalysis.decisions.decision1": "a"},
        "subanalysis.output1#u2": {"subanalysis.decisions.decision1": "b"},
        "subanalysis.unread#u1": {
            "subanalysis.decisions.decision1": "a",
            "subanalysis.inner.decisions.decision2": "a",
        },
        "subanalysis.unread#u2": {
            "subanalysis.decisions.decision1": "b",
            "subanalysis.inner.decisions.decision2": "b",
        },
        "subanalysis.inner.output2#u1": {"subanalysis.inner.decisions.decision2": "a"},
        "subanalysis.inner.output2#u2": {"subanalysis.inner.decisions.decision2": "b"},
        "upstream.output1#u1": {"upstream.decisions.decision1": "a"},
        "upstream.output1#v1": {"upstream.decisions.decision1": "b"},
        "upstream.inner.output2#v1": {"upstream.inner.decisions.decision2": "a"},
    }


PARENT = """\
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
universes:
  u1: {decisions: {decision1: a}}
findings:
  insight1:
    claim: The stage reads the parent's input and result.
    evidence: [{artifact: stage.output3}]
"""
"""The top of a repository, whose `stage` is a sub-analysis."""

READS_PARENT = """\
spec_version: "0.1.0"
analyses:
  parent: {path: ..}
inputs:
  input3: {path: data/input3.csv}
outputs:
  output3:
    type: table
    format: csv
    inputs: [input3, parent.input1, parent.output1#u1]
    recipe:
      command: >-
        python src/output3.py '{inputs.input3}' '{inputs.parent.input1}'
        '{inputs.parent.output1#u1}' '{output}'
"""
"""`stage`, which gives its parent an alias and reads its input and its result in `u1`."""


@pytest.fixture(scope="module")
def reads_parent(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {
        "astra.yaml": PARENT,
        "data/input1.csv": "1\n",
        "stage/astra.yaml": READS_PARENT,
        "stage/data/input3.csv": "3\n",
    }
    return repository(tmp_path_factory.mktemp("reads_parent"), files)


def test_the_models_paths_are_from_the_folder_of_the_analysis_asked_for(reads_parent: Path) -> None:
    """Every path of the model is from the folder of the analysis asked for, wherever that is in
    its repository: asked for `stage`, its own files are named from its folder, which is `.`,
    and the root's, the analysis above it, climb out of it, as does the folder the root's
    result runs in. Keys, refs and ids are still from the root, whose key is "": `stage`'s
    alias `parent` reaches it, and the root's finding cites `stage.output3`'s one result. The
    pin `#u1` names the entry at the root of `stage`'s repository, so nothing is noted."""
    analysis = api.resolve(reads_parent / "stage")
    root, stage = analysis.analyses
    assert [(each.key, each.folder, dict(each.declares)) for each in analysis.analyses] == [
        ("", "..", {}),
        ("stage", ".", {"parent": ""}),
    ]
    assert stage.inputs == (api.Input("stage.inputs.input3", "data/input3.csv"),)
    assert root.inputs == (api.Input("inputs.input1", "../data/input1.csv"),)
    (finding,) = root.findings
    assert (finding.ref, [evidence.cites for evidence in finding.evidence]) == (
        "findings.insight1",
        [("stage.output3",)],
    )
    assert [
        (r.id, r.record_path, r.file_path, runs_in(analysis, r), r.command)
        for r in analysis.results
    ] == [
        (
            "output1#u1",
            "../.astra/records/u1/output1.json",
            "../results/u1/output1.json",
            "..",
            "python src/output1.py 'data/input1.csv' 'a' 'results/u1/output1.json'",
        ),
        (
            "stage.output3",
            ".astra/records/output3.json",
            "results/output3.csv",
            ".",
            "python src/output3.py 'data/input3.csv' '../data/input1.csv' "
            "'../results/u1/output1.json' 'results/output3.csv'",
        ),
    ]
    assert analysis.results[1].inputs == (
        api.Source("input3", input="stage.inputs.input3"),
        api.Source("parent.input1", input="inputs.input1"),
        api.Source("parent.output1#u1", result="output1#u1"),
    )
    assert analysis.notes == ()


# --- Outputs nothing reads ---


UNREAD = """\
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
universes:
  u1: {decisions: {decision1: a%(lone)s}}
  u2: {decisions: {decision1: b%(lone)s}}
"""
"""A root that names nothing of `stage` or `lone`, the folders below it; `%(lone)s` is what
its universes select for `lone`'s decision."""

READS_LONE = """\
spec_version: "0.1.0"
analyses:
  lone: {path: ../lone}
outputs:
  reader:
    type: metric
    format: json
    inputs: [lone.out]
    recipe:
      command: python make.py '{inputs.lone.out}' '{output}'
"""
"""`stage`, with no decisions, whose `reader` reads `lone`'s `out` without a pin."""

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


def test_an_output_nothing_reads_has_a_result_in_each_universe_kept_in_its_own_folder(
    tmp_path: Path,
) -> None:
    """Results *results in scope*: every output of the repository that no case names is a
    starting point, whichever analysis declares it and whether or not the root refers to it.
    `stage.reader` and `lone.out`, which it reads, are in scope in each of the root's
    universes, each kept in its own analysis's folder under its own id, and nothing is noted.
    Both analyses are in the model, known by their folders."""
    files = {
        "astra.yaml": UNREAD % {"lone": ", lone.d: a"},
        "stage/astra.yaml": READS_LONE,
        "lone/astra.yaml": LONE,
    }
    top = repository(tmp_path, files)
    assert api.validate(top).diagnostics == ()
    analysis = api.resolve(top)
    assert {result.id: kept(result) for result in analysis.results} == {
        "output1#u1": ("output1#u1", ".astra/records/u1/output1.json", "results/u1/output1.json"),
        "output1#u2": ("output1#u2", ".astra/records/u2/output1.json", "results/u2/output1.json"),
        "lone.out#u1": ("out#u1", "lone/.astra/records/u1/out.json", "lone/results/u1/out.json"),
        "lone.out#u2": ("out#u2", "lone/.astra/records/u2/out.json", "lone/results/u2/out.json"),
        "stage.reader#u1": (
            "reader#u1",
            "stage/.astra/records/u1/reader.json",
            "stage/results/u1/reader.json",
        ),
        "stage.reader#u2": (
            "reader#u2",
            "stage/.astra/records/u2/reader.json",
            "stage/results/u2/reader.json",
        ),
    }
    assert each_after_what_it_reads(analysis)
    reader = by_id(analysis)["stage.reader#u1"]
    assert (reader.output, reader.universe, runs_in(analysis, reader)) == (
        "stage.outputs.reader",
        "universes.u1",
        "stage",
    )
    assert reader.inputs == (api.Source("lone.out", result="lone.out#u1"),)
    assert reader.command == (
        "python make.py '../lone/results/u1/out.json' 'results/u1/reader.json'"
    )
    assert analysis.notes == ()
    assert [(each.key, each.folder, dict(each.declares)) for each in analysis.analyses] == [
        ("", ".", {}),
        ("lone", "lone", {}),
        ("stage", "stage", {"lone": "lone"}),
    ]
    assert [output.ref for output in by_key(analysis)["lone"].outputs] == ["lone.outputs.out"]
    assert {
        universe.ref: dict(universe.selection) for universe in analysis.analyses[0].universes
    } == {
        "universes.u1": {"decisions.decision1": "a", "lone.decisions.d": "a"},
        "universes.u2": {"decisions.decision1": "b", "lone.decisions.d": "a"},
    }


def test_a_universe_selects_for_the_decision_of_an_output_nothing_reads(tmp_path: Path) -> None:
    """`lone.out` is in scope in each universe though nothing of the root's reads it, so each
    uses its decision `d` and must select for it (Elements *a shared decision*): with nothing
    selected, each universe breaks `MISSING_DECISION`, and the analysis resolves to nothing."""
    files = {
        "astra.yaml": UNREAD % {"lone": ""},
        "stage/astra.yaml": READS_LONE,
        "lone/astra.yaml": LONE,
    }
    top = repository(tmp_path, files)
    found = api.validate(top).diagnostics
    assert [(d.code, d.location.file, d.location.pointer) for d in found] == [
        ("MISSING_DECISION", "astra.yaml", "/universes/u1/decisions"),
        ("MISSING_DECISION", "astra.yaml", "/universes/u2/decisions"),
    ]
    with pytest.raises(api.InvalidAnalysisError):
        api.resolve(top)


def test_the_model_is_the_same_from_the_root_and_from_a_folder_but_for_its_paths(
    tmp_path: Path,
) -> None:
    """The stack is the repository's, whichever of its analyses is asked for: from `stage`,
    which reads `lone` and never the root, and from `lone`, which reads nothing, `resolve`
    gives the analyses and results it gives from the root, under the same keys, refs and ids,
    in the same order, with the same notes. Only the paths differ, each from the folder asked
    for."""
    files = {
        "astra.yaml": UNREAD % {"lone": ", lone.d: a"},
        "stage/astra.yaml": READS_LONE,
        "lone/astra.yaml": LONE,
    }
    top = repository(tmp_path, files)
    from_root = api.resolve(top)

    def pathless(analysis: api.ResolvedAnalysis) -> api.ResolvedAnalysis:
        return replace(
            analysis,
            analyses=tuple(replace(each, folder="") for each in analysis.analyses),
            results=tuple(replace(r, record_path="", file_path="") for r in analysis.results),
        )

    for folder, own in (("stage", "stage.reader#u1"), ("lone", "lone.out#u1")):
        asked = api.resolve(top / folder)
        assert pathless(asked) == pathless(from_root)
        assert (by_key(asked)[folder].folder, by_key(asked)[""].folder) == (".", "..")
        assert by_id(asked)[own].file_path == by_id(from_root)[own].file_path.removeprefix(
            f"{folder}/"
        )
        assert by_id(asked)["output1#u1"].file_path == "../results/u1/output1.json"
    assert by_key(api.resolve(top / "stage"))["lone"].folder == "../lone"


# --- One result through two addresses ---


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

PAIR = """\
spec_version: "0.1.0"
analyses:
  inner: {path: stage/inner}
outputs:
  through_inner:
    type: metric
    format: json
    inputs: [inner.output1]
    recipe:
      command: python make.py '{inputs.inner.output1}' '{output}'
  through_stage:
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
  through_both:
    type: table
    format: csv
    inputs: [inner.output1#u1, stage.inner.output1#u1, inner.output1#u2]
    recipe:
      command: cat {inputs} > '{output}'
universes:
  u1: {decisions: {stage.inner.decision1: a}}
  u2: {derived_from: u1, decisions: {inner.decision1: b}}
"""
"""The root gives `stage/inner` the alias `inner`, and reads its `output1` through the alias
and through its folders, `stage.inner`; `stage`'s `staged` reads it as its own `inner`. `u1`
selects its decision by its folders, and `u2`, derived from it, by the alias."""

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

PAIR_FILES = {"astra.yaml": PAIR, "stage/astra.yaml": STAGE, "stage/inner/astra.yaml": INNER}


def test_a_result_read_through_an_alias_and_through_its_folders_is_one_result(
    tmp_path: Path,
) -> None:
    """`inner`'s `output1` is made once in each universe, and kept and recorded in its own
    folder, under its own id: one result, whose id is its address through its folders,
    whichever address an entry names it by. An output that lists both spellings has an entry of
    each, reading that one result (RFC 0010 *Grouping folders*), and each command is filled
    with the one file. Nothing is said of it: a result has one place."""
    top = repository(tmp_path, PAIR_FILES)
    assert api.validate(top).diagnostics == ()
    analysis = api.resolve(top)
    found = by_id(analysis)
    inner = found["stage.inner.output1#u1"]
    assert kept(inner) == (
        "output1#u1",
        "stage/inner/.astra/records/u1/output1.json",
        "stage/inner/results/u1/output1.json",
    )
    assert "inner.output1#u1" not in found
    assert [r.id for r in analysis.results if r.output == "stage.inner.outputs.output1"] == [
        "stage.inner.output1#u1",
        "stage.inner.output1#u2",
    ]
    assert inner.command == "python make.py 'a' 'results/u1/output1.json'"
    assert {
        id_: (found[id_].inputs, found[id_].command)
        for id_ in ("through_inner#u1", "through_stage#u1", "stage.staged#u1")
    } == {
        "through_inner#u1": (
            (api.Source("inner.output1", result="stage.inner.output1#u1"),),
            "python make.py 'stage/inner/results/u1/output1.json' 'results/u1/through_inner.json'",
        ),
        "through_stage#u1": (
            (api.Source("stage.inner.output1", result="stage.inner.output1#u1"),),
            "python make.py 'stage/inner/results/u1/output1.json' 'results/u1/through_stage.json'",
        ),
        "stage.staged#u1": (
            (api.Source("inner.output1", result="stage.inner.output1#u1"),),
            "python make.py 'inner/results/u1/output1.json' 'results/u1/staged.json'",
        ),
    }
    both = found["through_both"]
    assert both.inputs == (
        api.Source("inner.output1#u1", result="stage.inner.output1#u1"),
        api.Source("stage.inner.output1#u1", result="stage.inner.output1#u1"),
        api.Source("inner.output1#u2", result="stage.inner.output1#u2"),
    )
    assert both.command == (
        "cat stage/inner/results/u1/output1.json stage/inner/results/u1/output1.json "
        "stage/inner/results/u2/output1.json > 'results/through_both.csv'"
    )
    assert analysis.notes == ()


def test_an_analysis_read_as_the_root_is_has_its_folders_as_its_key(tmp_path: Path) -> None:
    """`stage/inner` is the root's `inner` and, by its folders, `stage.inner`: its key is its
    address from the root through its folders, which every ref into it begins with, however a
    file spells the address, and which each alias that reaches it gives. `u1` selects its
    decision by its folders and `u2`, derived from it, replaces that by the alias: one decision
    (Elements)."""
    analysis = api.resolve(repository(tmp_path, PAIR_FILES))
    assert [(each.key, each.folder, dict(each.declares)) for each in analysis.analyses] == [
        ("", ".", {"inner": "stage.inner"}),
        ("stage", "stage", {}),
        ("stage.inner", "stage/inner", {}),
    ]
    root = analysis.analyses[0]
    assert {universe.ref: dict(universe.selection) for universe in root.universes} == {
        "universes.u1": {"stage.inner.decisions.decision1": "a"},
        "universes.u2": {"stage.inner.decisions.decision1": "b"},
    }
    assert by_id(analysis)["stage.inner.output1#u2"].output == "stage.inner.outputs.output1"
    assert root.outputs[0].inputs == (
        api.AuthoredReference("inner.output1", "stage.inner.outputs.output1"),
    )
    assert root.outputs[3].inputs[1] == api.AuthoredReference(
        "stage.inner.output1#u1", "stage.inner.outputs.output1", "universes.u1"
    )


def test_a_decision_an_output_lists_under_two_addresses_is_one_of_its_decisions(
    tmp_path: Path,
) -> None:
    """An output's `decisions` are by ref, each once: `through_inner` lists `inner`'s decision
    as `inner.decision1` and as `stage.inner.decision1`, two spellings of one decision. Its
    command still fills a placeholder for each entry as written."""
    listing = PAIR.replace(
        "    inputs: [inner.output1]\n    recipe:\n"
        "      command: python make.py '{inputs.inner.output1}' '{output}'\n",
        "    inputs: [inner.output1]\n"
        "    decisions: [inner.decision1, stage.inner.decision1]\n    recipe:\n"
        "      command: >-\n"
        "        python make.py '{inputs.inner.output1}' '{decisions.inner.decision1}'\n"
        "        '{decisions.stage.inner.decision1}' '{output}'\n",
    )
    assert listing != PAIR
    analysis = api.resolve(repository(tmp_path, {**PAIR_FILES, "astra.yaml": listing}))
    assert analysis.analyses[0].outputs[0] == api.Output(
        "outputs.through_inner",
        "metric",
        "json",
        decisions=("stage.inner.decisions.decision1",),
        inputs=(api.AuthoredReference("inner.output1", "stage.inner.outputs.output1"),),
    )
    assert by_id(analysis)["through_inner#u2"].command == (
        "python make.py 'stage/inner/results/u2/output1.json' 'b' 'b' "
        "'results/u2/through_inner.json'"
    )


# --- A folder that only groups analyses ---


GROUPED = """\
spec_version: "0.1.0"
analyses:
  clean: {path: stages/cleaning}
outputs:
  report:
    type: report
    format: txt
    inputs: [stages.cleaning.catalog, clean.catalog]
    recipe:
      command: cat {inputs} > '{output}'
"""
"""A root that reads `catalog` of `stages/cleaning` by its folders, of which `stages` holds no
`astra.yaml`, and by the alias `clean`."""

CLEANING = """\
spec_version: "0.1.0"
analyses:
  root: {path: ../..}
inputs:
  raw: {path: data/raw.csv}
outputs:
  catalog:
    type: data
    format: csv
    inputs: [raw]
    recipe:
      command: python clean.py '{inputs.raw}' '{output}'
"""


def test_a_folder_that_only_groups_analyses_gives_a_key_its_name(tmp_path: Path) -> None:
    """Elements *namespaces*: `stages/` holds no `astra.yaml`, and contributes its name: the
    analysis in `stages/cleaning` has the key `stages.cleaning`, its output the ref
    `stages.cleaning.outputs.catalog` and its result the id `stages.cleaning.catalog`, whichever
    spelling reads it. The grouping folder is no analysis of the model, and has no record store:
    the result is kept in `stages/cleaning/`. The stage's `root: {path: ../..}` reaches the
    root."""
    files = {
        "astra.yaml": GROUPED,
        "stages/cleaning/astra.yaml": CLEANING,
        "stages/cleaning/data/raw.csv": "1\n",
    }
    top = repository(tmp_path, files)
    assert api.validate(top).diagnostics == ()
    analysis = api.resolve(top)
    assert [(each.key, each.folder, dict(each.declares)) for each in analysis.analyses] == [
        ("", ".", {"clean": "stages.cleaning"}),
        ("stages.cleaning", "stages/cleaning", {"root": ""}),
    ]
    catalog, report = analysis.results
    assert (catalog.id, catalog.output, kept(catalog), catalog.command) == (
        "stages.cleaning.catalog",
        "stages.cleaning.outputs.catalog",
        (
            "catalog",
            "stages/cleaning/.astra/records/catalog.json",
            "stages/cleaning/results/catalog.csv",
        ),
        "python clean.py 'data/raw.csv' 'results/catalog.csv'",
    )
    assert catalog.inputs == (api.Source("raw", input="stages.cleaning.inputs.raw"),)
    assert report.inputs == (
        api.Source("stages.cleaning.catalog", result="stages.cleaning.catalog"),
        api.Source("clean.catalog", result="stages.cleaning.catalog"),
    )
    assert report.command == (
        "cat stages/cleaning/results/catalog.csv stages/cleaning/results/catalog.csv > "
        "'results/report.txt'"
    )
    below = api.resolve(top / "stages" / "cleaning")
    assert [(each.key, each.folder) for each in below.analyses] == [
        ("", "../.."),
        ("stages.cleaning", "."),
    ]
    assert [(r.id, r.file_path) for r in below.results] == [
        ("stages.cleaning.catalog", "results/catalog.csv"),
        ("report", "../../results/report.txt"),
    ]


# --- The key of an analysis read at a commit ---


TIES = """\
spec_version: "0.1.0"
analyses:
  b: %(shared)s
  a: %(shared)s
outputs:
  result:
    type: metric
    format: json
    inputs: [b.result, y.z.result, x.z.result]
    recipe:
      command: python make.py {inputs} '{output}'
"""
"""A root that declares one repository at one commit as `b` then `a`, and reads `z` through `y`
then `x`, each of which declares it."""

DECLARES_Z = """\
spec_version: "0.1.0"
analyses:
  z: %(z)s
"""


def test_an_analysis_read_at_a_commit_has_the_shortest_address_that_leads_to_its_commit(
    tmp_path: Path,
) -> None:
    """An analysis read at a commit has no folder in the working tree: its key is the shortest
    address that leads into its repository at that commit. `shared` is reached by the aliases
    `b` and `a`, and `z` by `y.z` and `x.z`: each is known by the first in alphabetical order,
    whatever order its file declares them in, and by that key wherever it is named: in
    `declares`, in a ref, and in the id of a result of its own. Reached by a shorter address
    too, `near`, it is known by that one. `x` and `y`, read as the root is, are
    known by their folders. The analyses come by key, the root first."""
    declared = {
        "shared": by_url(tmp_path / "shared", {"astra.yaml": MINIMAL}),
        "z": by_url(tmp_path / "z", {"astra.yaml": MINIMAL, "note.txt": "z\n"}),
    }
    files = {
        "astra.yaml": TIES % declared,
        "x/astra.yaml": DECLARES_Z % declared,
        "y/astra.yaml": DECLARES_Z % declared,
    }
    top = repository(tmp_path / "root", files)
    assert api.validate(top).diagnostics == ()
    analysis = api.resolve(top)
    assert [
        (each.key, each.folder, dict(each.declares), each.commit is not None)
        for each in analysis.analyses
    ] == [
        ("", ".", {"b": "a", "a": "a"}, False),
        ("a", ".", {}, True),
        ("x", "x", {"z": "x.z"}, False),
        ("x.z", ".", {}, True),
        ("y", "y", {"z": "x.z"}, False),
    ]
    assert [(result.id, result.output) for result in analysis.results] == [
        ("a.result", "a.outputs.result"),
        ("x.z.result", "x.z.outputs.result"),
        ("result", "outputs.result"),
    ]
    assert analysis.results[2].inputs == (
        api.Source("b.result", result="a.result"),
        api.Source("y.z.result", result="x.z.result"),
        api.Source("x.z.result", result="x.z.result"),
    )
    assert [result.command for result in analysis.results] == [None, None, None]
    nearer = TIES.replace("  a: %(shared)s\n", "  a: %(shared)s\n  near: %(z)s\n")
    assert nearer != TIES
    analysis = api.resolve(repository(top, {"astra.yaml": nearer % declared}))
    assert [(each.key, dict(each.declares)) for each in analysis.analyses] == [
        ("", {"b": "a", "a": "a", "near": "near"}),
        ("a", {}),
        ("near", {}),
        ("x", {"z": "near"}),
        ("y", {"z": "near"}),
    ]
    assert analysis.results[2].inputs[1:] == (
        api.Source("y.z.result", result="near.result"),
        api.Source("x.z.result", result="near.result"),
    )


# --- An analysis from a commit ---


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

FROM_COMMIT = """\
spec_version: "0.1.0"
analyses:
  lib: {path: ., commit: "%s"}
outputs:
  result:
    type: table
    format: csv
    inputs: [lib.out#v1, lib.once]
    recipe:
      command: python make.py {inputs} '{output}'
  alone:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
"""
"""A root that reads `lib`, its own folder at a commit where it held `LIB`, only as `lib` builds
it: its `out` pinned to `lib`'s own `v1`, and its `once`, built once; and `alone`, which reads
nothing. What is read at a commit selects its own decisions, so no universe of the root does."""


TABLES = """\
spec_version: "0.1.0"
inputs:
  table: {path: data/table.csv}
outputs:
  once:
    type: metric
    format: json
    inputs: [table]
    recipe:
      command: python make.py '{inputs.table}' '{output}'
"""
"""An analysis with an input, and an output built once that reads it."""

READS_TABLES = """\
spec_version: "0.1.0"
analyses:
  earlier: {path: .., commit: "%s"}
inputs:
  own: {path: data/own.csv}
outputs:
  reads_input:
    type: metric
    format: json
    inputs: [earlier.lib.table, own]
    recipe:
      command: python make.py {inputs} '{output}'
  reads_result:
    type: metric
    format: json
    inputs: [earlier.lib.once]
    recipe:
      command: python make.py {inputs} '{output}'
  alone:
    type: metric
    format: json
    inputs: [own]
    recipe:
      command: python make.py {inputs} '{output}'
"""
"""An analysis in a folder below its repository's top, which declares its repository at a
commit, the top of it as a `path` with a `commit` must, and reads an input and a result of
`lib` there, by its folder's name, and an input of its own."""

READS_SUB = """\
spec_version: "0.1.0"
outputs:
  all:
    type: table
    format: csv
    inputs: [sub.reads_input, sub.reads_result, sub.alone]
    recipe:
      command: cat {inputs} > '{output}'
"""
"""The root above `sub`, which reads each of its outputs, so each is in scope."""


def reading_tables(top: Path) -> str:
    """The repository at `top` whose `sub` reads `lib`, beside it, as it was at the commit that
    first held both; gives that commit. `lib` is there in the working tree too, where its
    `once` is another result."""
    files = {
        "astra.yaml": 'spec_version: "0.1.0"\n',
        "lib/astra.yaml": TABLES,
        "lib/data/table.csv": "1\n",
        "sub/astra.yaml": MINIMAL,
        "sub/data/own.csv": "2\n",
    }
    commit = head(repository(top, files))
    repository(top, {"astra.yaml": READS_SUB, "sub/astra.yaml": READS_TABLES % commit})
    return commit


def test_a_result_that_reads_a_file_at_a_commit_has_no_command(tmp_path: Path) -> None:
    """A file of an analysis read at a commit is no file of the working tree: `lib`'s input and
    its result there are in that commit's tree, their paths from the top of its repository,
    whichever folder is asked for, as is `lib`'s folder. A result that reads either isn't built
    from the working tree alone and has no command, beside one that reads only its own
    analysis's input, from its folder. `lib`'s result there is a result from a commit: it gives
    the commit, and is kept in `lib`'s folder there. The `lib` of the working tree is another
    analysis, whose `once`, which nothing reads, is in scope and built as any other."""
    commit = reading_tables(tmp_path)
    assert api.validate(tmp_path / "sub").diagnostics == ()
    analysis = api.resolve(tmp_path / "sub")
    found = by_key(analysis)
    sub, lib, live = found["sub"], found["sub.earlier.lib"], found["lib"]
    assert (sub.folder, sub.commit, sub.inputs) == (
        ".",
        None,
        (api.Input("sub.inputs.own", "data/own.csv"),),
    )
    assert (lib.folder, lib.commit, lib.inputs) == (
        "lib",
        api.Commit(commit),
        (api.Input("sub.earlier.lib.inputs.table", "lib/data/table.csv"),),
    )
    assert (live.folder, live.commit, live.inputs) == (
        "../lib",
        None,
        (api.Input("lib.inputs.table", "../lib/data/table.csv"),),
    )
    assert {result.id: (result.inputs, result.command) for result in analysis.results} == {
        "sub.reads_input": (
            (
                api.Source("earlier.lib.table", input="sub.earlier.lib.inputs.table"),
                api.Source("own", input="sub.inputs.own"),
            ),
            None,
        ),
        "sub.earlier.lib.once": (
            (api.Source("table", input="sub.earlier.lib.inputs.table"),),
            None,
        ),
        "sub.reads_result": (
            (api.Source("earlier.lib.once", result="sub.earlier.lib.once"),),
            None,
        ),
        "sub.alone": (
            (api.Source("own", input="sub.inputs.own"),),
            "python make.py data/own.csv 'results/alone.json'",
        ),
        "all": (
            (
                api.Source("sub.reads_input", result="sub.reads_input"),
                api.Source("sub.reads_result", result="sub.reads_result"),
                api.Source("sub.alone", result="sub.alone"),
            ),
            "cat sub/results/reads_input.json sub/results/reads_result.json "
            "sub/results/alone.json > 'results/all.csv'",
        ),
        "lib.once": (
            (api.Source("table", input="lib.inputs.table"),),
            "python make.py 'data/table.csv' 'results/once.json'",
        ),
    }
    results = by_id(analysis)
    once, reads_result = results["sub.earlier.lib.once"], results["sub.reads_result"]
    assert (kept(once), once.commit) == (
        ("once", "lib/.astra/records/once.json", "lib/results/once.json"),
        api.Commit(commit),
    )
    assert (kept(results["lib.once"]), results["lib.once"].commit) == (
        ("once", "../lib/.astra/records/once.json", "../lib/results/once.json"),
        None,
    )
    assert (kept(reads_result), reads_result.commit) == (
        ("reads_result", ".astra/records/reads_result.json", "results/reads_result.json"),
        None,
    )
    assert kept(results["all"]) == (
        "all",
        "../.astra/records/all.json",
        "../results/all.csv",
    )


def test_a_folder_of_a_repository_declared_at_a_commit_has_the_alias_then_its_name_as_its_key(
    tmp_path: Path,
) -> None:
    """A `path` with a `commit` names the top of a repository (`COMMIT_OF_SUB_ANALYSIS`), so the
    root of what is read at a commit always has an address: `sub`'s alias `earlier` reaches its
    repository at a commit, whose key is the shortest address that reaches it, `sub.earlier`,
    and each analysis of that tree is reached from there by its folder's name, as
    `sub.earlier.lib`. Each comes with its folder in that commit's tree and the commit, after
    the analyses of the working tree, where `lib` and `sub` are other analyses. No key holds
    anything but ids and dots."""
    commit = reading_tables(tmp_path)
    analysis = api.resolve(tmp_path)
    assert [(each.key, each.folder, each.commit) for each in analysis.analyses] == [
        ("", ".", None),
        ("lib", "lib", None),
        ("sub", "sub", None),
        ("sub.earlier", ".", api.Commit(commit)),
        ("sub.earlier.lib", "lib", api.Commit(commit)),
        ("sub.earlier.sub", "sub", api.Commit(commit)),
    ]
    assert dict(by_key(analysis)["sub"].declares) == {"earlier": "sub.earlier"}
    above = by_key(analysis)["sub.earlier"]
    assert (above.inputs, above.outputs, above.universes) == ((), (), ())
    assert [output.ref for output in by_key(analysis)["sub.earlier.lib"].outputs] == [
        "sub.earlier.lib.outputs.once"
    ]


def test_a_folder_declared_on_its_own_at_a_commit_does_not_resolve(tmp_path: Path) -> None:
    """Declared as `{path: ../lib, commit: ...}`, a folder of the repository on its own, the
    root above it there would have no address: the stack breaks `COMMIT_OF_SUB_ANALYSIS`, at
    the declaration's `path`, and resolves to nothing."""
    commit = reading_tables(tmp_path)
    alone = READS_TABLES.replace("path: ..,", "path: ../lib,").replace("earlier.lib.", "earlier.")
    repository(tmp_path, {"sub/astra.yaml": alone % commit})
    report = api.validate(tmp_path)
    assert [(d.code, d.location.file, d.location.pointer) for d in report.diagnostics] == [
        ("COMMIT_OF_SUB_ANALYSIS", "sub/astra.yaml", "/analyses/earlier/path")
    ]
    with pytest.raises(api.InvalidAnalysisError):
        api.resolve(tmp_path)


CHOSEN = """\
spec_version: "0.1.0"
decisions:
  d: {options: {a: {}, b: {}}}
outputs:
  out:
    type: data
    format: txt
    decisions: [d]
    recipe:
      command: echo '{decisions.d}' > '{output}'
"""
"""An analysis whose `out` is built per universe."""

READS_OUT = """\
spec_version: "0.1.0"
%s
outputs:
  result:
    type: data
    format: txt
    inputs: [%s]
    recipe:
      command: cat {inputs} > '{output}'
"""
"""A root with `universes` or `analyses`, and an output that reads one entry."""


def test_a_repository_declared_at_a_commit_gives_its_universes_under_its_alias(
    tmp_path: Path,
) -> None:
    """`x` is the repository at a commit, and `x.a.b.c` its `a/b/c` there, reached through the
    folders `a`, which holds an analysis, and `a/b`, which only groups. The stack holds every
    analysis of that tree (Rules *stack*), each under `x`'s key and its folders' names; the
    universe the pin names, which that commit's root defines, has its ref under `x`."""
    universes = "universes:\n  v1: {decisions: {a.b.c.d: a}}"
    files = {
        "astra.yaml": READS_OUT % (universes, "a.b.c.out"),
        "a/astra.yaml": 'spec_version: "0.1.0"\n',
        "a/b/c/astra.yaml": CHOSEN,
    }
    top = repository(tmp_path, files)
    commit = api.Commit(head(top))
    declares = f'analyses:\n  x: {{path: ., commit: "{commit.id}"}}'
    repository(top, {"astra.yaml": READS_OUT % (declares, "x.a.b.c.out#v1")})
    for path in ("a/b/c/astra.yaml", "a/astra.yaml"):
        (top / path).unlink()
    git(top, "commit", "--quiet", "--all", "--message", "only the root")
    analysis = api.resolve(top)
    assert [(each.key, each.folder, each.commit) for each in analysis.analyses] == [
        ("", ".", None),
        ("x", ".", commit),
        ("x.a", "a", commit),
        ("x.a.b.c", "a/b/c", commit),
    ]
    assert [[universe.ref for universe in each.universes] for each in analysis.analyses] == [
        [],
        ["x.universes.v1"],
        [],
        [],
    ]
    out = analysis.results[0]
    assert (out.id, out.universe, kept(out), out.commit) == (
        "x.a.b.c.out#v1",
        "x.universes.v1",
        ("out#v1", "a/b/c/.astra/records/v1/out.json", "a/b/c/results/v1/out.txt"),
        commit,
    )
    assert made_with(analysis, out) == {"x.a.b.c.decisions.d": "a"}
    assert not any("^" in each.key for each in analysis.analyses)


def test_a_submodules_result_in_its_own_universe_is_read_through_an_import(tmp_path: Path) -> None:
    """Elements *imported*: an import's `analysis` addresses the repository root that defines
    the universe, here a submodule at `vendor/lib/`, below a folder that only groups. The
    submodule's key is its folders from the root, through the gitlink, and its own `stage`'s
    comes after it. The result is the submodule's own, built in its `v1`, kept in its `stage`
    at the commit the gitlink records, under that universe's own id and not the import's."""
    universes = "universes:\n  v1: {decisions: {stage.d: a}}"
    files = {"astra.yaml": READS_OUT % (universes, "stage.out"), "stage/astra.yaml": CHOSEN}
    lib = repository(tmp_path / "lib", files)
    top = git_init(tmp_path / "root")
    git(top, "submodule", "add", "--quiet", lib.as_uri(), "vendor/lib")
    imported = "universes:\n  release: {analysis: vendor.lib, universe: v1}"
    repository(top, {"astra.yaml": READS_OUT % (imported, "vendor.lib.stage.out#release")})
    assert api.validate(top).diagnostics == ()
    analysis = api.resolve(top, commits=".commits")
    commit = api.Commit(head(lib))
    assert [(each.key, each.folder, each.commit) for each in analysis.analyses] == [
        ("", ".", None),
        ("vendor.lib", ".", commit),
        ("vendor.lib.stage", "stage", commit),
    ]
    assert analysis.analyses[0].universes == ()  # an import is no universe of the root's
    out, result = analysis.results
    assert (out.id, out.output, out.universe, out.commit, out.command) == (
        "vendor.lib.stage.out#v1",
        "vendor.lib.stage.outputs.out",
        "vendor.lib.universes.v1",
        commit,
        None,
    )
    assert kept(out) == ("out#v1", "stage/.astra/records/v1/out.json", "stage/results/v1/out.txt")
    assert result.inputs == (
        api.Source("vendor.lib.stage.out#release", result="vendor.lib.stage.out#v1"),
    )
    assert result.command == (
        f"cat .commits/{commit.id}/stage/results/v1/out.txt > 'results/result.txt'"
    )
    assert analysis.notes == ()  # the pin names an import, not a universe by the fallback


def test_a_submodule_is_read_at_the_commit_its_gitlink_has_in_head(tmp_path: Path) -> None:
    """Elements *Git submodule*: the name `lib` follows the gitlink in HEAD, and what it reaches
    is an analysis from a commit, the submodule's own, whatever its checkout holds: with the
    checkout moved on to a commit that removes `once`, the root still reads `once` as the
    recorded commit has it. Its result is a result from a commit, kept in the submodule's tree
    and never built here, so it has no command, nor has what reads its file, unless `resolve`
    is given where a runner puts a commit's files. The commit is one a local repository holds,
    so it names no remote."""
    lib = repository(tmp_path / "lib", {"astra.yaml": TABLES, "data/table.csv": "1\n"})
    recorded = head(lib)
    root = """\
spec_version: "0.1.0"
outputs:
  result:
    type: table
    format: csv
    inputs: [lib.once]
    recipe:
      command: python make.py {inputs} '{output}'
"""
    top = git_init(tmp_path / "root")
    git(top, "submodule", "add", "--quiet", lib.as_uri(), "lib")
    repository(top, {"astra.yaml": root})
    repository(top / "lib", {"astra.yaml": 'spec_version: "0.1.0"\n'})  # the checkout moves on
    assert head(top / "lib") != recorded
    assert api.validate(top).diagnostics == ()
    analysis = api.resolve(top)
    assert [(each.key, each.folder, each.commit) for each in analysis.analyses] == [
        ("", ".", None),
        ("lib", ".", api.Commit(recorded)),
    ]
    once, result = analysis.results
    assert (once.id, once.output, kept(once), once.commit, once.command) == (
        "lib.once",
        "lib.outputs.once",
        ("once", ".astra/records/once.json", "results/once.json"),
        api.Commit(recorded),
        None,
    )
    assert (result.inputs, result.commit, result.command) == (
        (api.Source("lib.once", result="lib.once"),),
        None,
        None,
    )
    given = by_id(api.resolve(top, commits=".commits"))
    assert given["result"].command == (
        f"python make.py .commits/{recorded}/results/once.json 'results/result.csv'"
    )
    assert given["lib.once"].command is None


# --- A result recorded before results were kept with their outputs ---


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
"""A root that knows `stage` as `calibration`, as every sub-analysis was once declared."""

SAMPLER = """\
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

REPLAY = """\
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

RECORD = """\
{
  "spec_version": "0.1.0", "address": "%s",
  "content_hash": "sha256:87428fc522803d31065e7bce3cf03fe475096631e5e07bbd7a0fde60c4cf25c7",
  "size": 2,
  "generated_by": {
    "commit": "%s", "environment": {"iri": "urn:example:posix"},
    "runner": {"id": "example", "version": "1"}
  }
}
"""
"""A record of `a\\n`."""


def test_a_result_at_a_commit_is_read_where_that_commit_recorded_it(tmp_path: Path) -> None:
    """Results *place*: for a per-universe sub-analysis result read at a commit, the record in
    the output's folder takes precedence; if it is absent, the record and bytes are where the
    producer kept them at that revision (astra-spec's case 138). At `earlier`, `stage`'s
    `sample` was recorded at the root, under the alias `calibration` the root gave `stage`,
    with that name in its record's `address`; at `later`, in `stage`'s own folder, where bytes
    left at the old place are no longer its. One address, `stage.sample`, reads each, and each
    is one result. `stage` at each commit has its folder after the alias that leads into that
    commit as its key, whatever alias that commit's own root gave it."""
    top = repository(tmp_path, {"astra.yaml": PRODUCER, "stage/astra.yaml": SAMPLER})
    built = head(top)
    files = {
        ".astra/records/original/calibration.sample.json": RECORD
        % ("calibration.sample#original", built),
        "results/original/calibration.sample.txt": "a\n",
    }
    earlier = head(repository(top, files))
    files = {
        "stage/.astra/records/original/sample.json": RECORD % ("sample#original", built),
        "stage/results/original/sample.txt": "a\n",
        "results/original/calibration.sample.txt": "obsolete\n",
    }
    later = head(repository(top, files))
    git(top, "rm", "-qr", ".astra", "results", "stage")
    repository(top, {"astra.yaml": REPLAY % (earlier, later)})
    assert [d.code for d in api.validate(top).diagnostics if d.level == "error"] == []
    analysis = api.resolve(top, commits=".commits")
    assert [each.key for each in analysis.analyses] == [
        "",
        "earlier",
        "earlier.stage",
        "later",
        "later.stage",
    ]
    old, new, replay = analysis.results
    assert (old.id, old.output, old.universe, old.commit) == (
        "earlier.stage.sample#original",
        "earlier.stage.outputs.sample",
        "earlier.universes.original",
        api.Commit(earlier),
    )
    assert kept(old) == (
        "calibration.sample#original",
        ".astra/records/original/calibration.sample.json",
        "results/original/calibration.sample.txt",
    )
    assert (new.id, new.output, new.universe, new.commit) == (
        "later.stage.sample#original",
        "later.stage.outputs.sample",
        "later.universes.original",
        api.Commit(later),
    )
    assert kept(new) == (
        "sample#original",
        "stage/.astra/records/original/sample.json",
        "stage/results/original/sample.txt",
    )
    assert replay.inputs == (
        api.Source("earlier.stage.sample#earlier_original", result=old.id),
        api.Source("later.stage.sample#later_original", result=new.id),
    )
    assert replay.command == (
        f"cat .commits/{earlier}/results/original/calibration.sample.txt "
        f".commits/{later}/stage/results/original/sample.txt > 'results/replay.txt'"
    )
    # A checker reads each record where the model says it is, and finds it the result's own.
    report = api.status(top)
    assert {id_: status.state for id_, status in report.statuses.items()} == {
        old.id: "unchanged",
        new.id: "unchanged",
        "replay": "missing",
    }
    assert [report.statuses[result.id].why for result in (old, new)] == [(), ()]


# --- what a recipe asks for, and the notes ---


ASKING = """\
spec_version: "0.1.0"
outputs:
  default:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
  own:
    type: metric
    format: json
    recipe:
      command: python make.py '{output}'
      resources: {cpus: 0.5, memory: 4GB, gpus: 1}
"""
"""An analysis with a recipe that asks for resources, and one that asks for none."""


def test_each_output_carries_what_its_recipe_asks_for(tmp_path: Path) -> None:
    """An output carries its recipe's `resources`, as written, which a runner schedules each of
    its results with."""
    top = repository(tmp_path, {"astra.yaml": ASKING})
    analysis = api.resolve(top)
    default, own = analysis.analyses[0].outputs
    assert default.resources is None
    assert own.resources == api.Resources(cpus=0.5, memory="4GB", gpus=1)
    assert [result.output for result in analysis.results] == ["outputs.default", "outputs.own"]


def test_a_pin_that_names_another_repositorys_universe_by_the_fallback_is_noted(
    pinning: Path,
) -> None:
    """The root's `upstream.output1#v1` names `upstream`'s `v1` only because the root of its
    own repository has no entry `v1`, so adding one would change what it names. That is noted,
    though it breaks no rule; the pins naming the root's own `u1` and its imports aren't."""
    analysis = api.resolve(pinning)
    (note,) = noted(analysis, "FALLBACK_PIN")
    assert (note.level, note.location.file, note.location.pointer) == (
        "note",
        "astra.yaml",
        "/outputs/output5/inputs/2",
    )
    assert note.message.startswith("`upstream.output1#v1` names `v1` of ")
    assert note.message.endswith(
        " only because the root of this repository has no universe `v1`: adding one, or an "
        "import of that id, would change what it names"
    )


QUIET = """\
spec_version: "0.1.0"
analyses:
  lib: {path: .., commit: "%s"}
outputs:
  quiet:
    type: table
    format: csv
    inputs: [lib.out#v1]
    recipe:
      command: python make.py {inputs} '{output}'
"""
"""A sub-analysis that declares its repository at a commit, and pins its `out` there to that
commit's `v1`, by the fallback."""


SWITCHED = """\
  either:
    switch: pick
    cases: {a: alone, b: stage.quiet}
decisions:
  pick: {options: {a: {}, b: {}}}
universes:
  u1: {decisions: {pick: a}}
"""
"""A switch that takes `stage.quiet` for an option no universe selects."""


def test_a_fallback_pin_is_noted_in_each_file_of_the_repository(tmp_path: Path) -> None:
    """The root's `result` reads `lib.out#v1` and `stage`'s `quiet` does too, each naming the
    earlier commit's `v1` as the root has none. Both are in scope, `quiet` though nothing
    refers to `stage`, so both pins are noted, each in its file."""
    top = repository(tmp_path, {"astra.yaml": LIB})
    commit = head(top)
    files = {"astra.yaml": FROM_COMMIT % commit, "stage/astra.yaml": QUIET % commit}
    analysis = api.resolve(repository(top, files))
    assert [(note.code, note.location.file, note.location.pointer) for note in analysis.notes] == [
        ("FALLBACK_PIN", "astra.yaml", "/outputs/result/inputs/0"),
        ("FALLBACK_PIN", "stage/astra.yaml", "/outputs/quiet/inputs/0"),
    ]
    assert "stage.quiet" in ids(analysis)


def test_a_fallback_pin_is_noted_only_where_something_in_scope_reads_through_it(
    tmp_path: Path,
) -> None:
    """Named only by a case of the root's `either` that no universe takes, `quiet` is in scope
    only where something in scope reads it, and nothing does: its pin isn't noted, as nothing
    in scope reads through it, and `quiet` has no result in scope, which is. The root's
    `result`, which reads the same, has its pin noted."""
    top = repository(tmp_path, {"astra.yaml": LIB})
    commit = head(top)
    files = {
        "astra.yaml": (FROM_COMMIT % commit) + SWITCHED,
        "stage/astra.yaml": QUIET % commit,
    }
    analysis = api.resolve(repository(top, files))
    assert [(note.code, note.location.file, note.location.pointer) for note in analysis.notes] == [
        ("FALLBACK_PIN", "astra.yaml", "/outputs/result/inputs/0"),
        ("OUT_OF_SCOPE", "stage/astra.yaml", "/outputs/quiet"),
    ]
    assert "stage.quiet" not in ids(analysis)


NOTED = """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}, c: {}}
  decision2:
    options: {x: {}, y: {}}
outputs:
  first:
    type: metric
    format: json
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: PYTHONPATH=../lib python -m first '{inputs.input1}' '{decisions.decision1}' {output}
  second:
    type: metric
    format: json
    inputs: [first]
    recipe:
      command: python src/second.py '{inputs.first}' '{output}'
  third:
    type: metric
    format: json
    inputs: [first]
    decisions: [decision2]
    recipe:
      command: python src/third.py '{inputs.first}' '{decisions.decision2}' '{output}'
universes:
  u1: {decisions: {decision1: a, decision2: x}}
  u2: {decisions: {decision1: a, decision2: y}}
  u3: {decisions: {decision1: b, decision2: x}}
"""
"""Three outputs, of which `first`'s command names `../lib`."""

NO_UNIVERSES = """\
spec_version: "0.1.0"
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  never:
    type: figure
    format: png
    decisions: [decision1]
    recipe:
      command: python src/never.py '{decisions.decision1}' '{output}'
"""
"""A root with no universes, whose `never` is built per universe."""


def test_each_output_with_no_result_in_scope_is_noted(pinning: Path, tmp_path: Path) -> None:
    """An output built per universe where the root of its repository has no universes has no
    result in scope, so a check never covers it: it is noted at the output, in each file read
    as the root is, the root's and that of a sub-analysis nothing refers to. An output that
    nothing reads is in scope all the same where the root has universes, and isn't noted."""
    assert noted(api.resolve(pinning), "OUT_OF_SCOPE") == []
    top = repository(tmp_path, {"astra.yaml": NO_UNIVERSES, "lone/astra.yaml": LONE})
    analysis = api.resolve(top)
    found = noted(analysis, "OUT_OF_SCOPE")
    assert [(n.level, n.location.file, n.location.pointer) for n in found] == [
        ("note", "astra.yaml", "/outputs/never"),
        ("note", "lone/astra.yaml", "/outputs/out"),
    ]
    assert [n.message for n in found] == [
        f"`{id_}` has no result in scope: it is built per universe and the repository has no "
        "universes, so a check never covers it"
        for id_ in ("never", "out")
    ]
    assert (analysis.results, analysis.analyses[0].universes) == ((), ())
    assert noted(analysis, "UNPLANNED_OUTPUT") == []


RULE = (
    "a recipe should run only code tracked in its analysis's folder, outside every folder "
    "below it that holds an analysis of its own, or that its output's inputs give it"
)
"""What a note on a command that names a path outside its analysis's folder ends with."""

CLIMBING = """\
spec_version: "0.1.0"
inputs:
  code: {path: data/code.txt}
  data: {path: data/data.txt}
outputs:
  result:
    type: metric
    format: json
    inputs: [code, data]
    recipe:
      command: >-
        %s
"""
"""An analysis with one output, whose command is the one a test gives it."""


def test_given_where_a_runner_puts_a_commits_files_a_result_that_reads_one_has_a_command(
    tmp_path: Path,
) -> None:
    """Asked for `sub`, below its repository's top, which reads `lib` as its repository had it
    at a commit. Given `commits`, a folder from the folder asked for, a result that reads
    `lib`'s input or its result there has a command, naming each file at `<commits>/<commit
    id>/` and its path in that commit's tree, from the top of its repository, as the recipe
    runs in `sub`. `lib`'s result there is still a result from a commit, which is never built,
    and has none."""
    commit = reading_tables(tmp_path)
    analysis = api.resolve(tmp_path / "sub", commits=".lightcone/commits")
    at = f".lightcone/commits/{commit}"
    assert {result.id: result.command for result in analysis.results} == {
        "sub.reads_input": f"python make.py {at}/lib/data/table.csv data/own.csv "
        "'results/reads_input.json'",
        "sub.earlier.lib.once": None,
        "sub.reads_result": f"python make.py {at}/lib/results/once.json "
        "'results/reads_result.json'",
        "sub.alone": "python make.py data/own.csv 'results/alone.json'",
        "all": "cat sub/results/reads_input.json sub/results/reads_result.json "
        "sub/results/alone.json > 'results/all.csv'",
        "lib.once": "python make.py 'data/table.csv' 'results/once.json'",
    }
    assert api.resolve(tmp_path / "sub").results == tuple(
        replace(result, command=None) if result.id.startswith("sub.reads_") else result
        for result in analysis.results
    )
    # The folder is from the one asked for: asked for the root, the files go under it.
    from_root = by_id(api.resolve(tmp_path, commits=".lightcone/commits"))
    assert from_root["sub.reads_result"].command == (
        f"python make.py ../{at}/lib/results/once.json 'results/reads_result.json'"
    )


@pytest.mark.parametrize("commits", ["", ".", "..", "../commits", "a/../..", "/abs/commits"])
def test_where_a_commits_files_go_is_a_folder_inside_the_analysiss(
    tmp_path: Path, commits: str
) -> None:
    top = repository(tmp_path, {"astra.yaml": MINIMAL})
    with pytest.raises(ValueError, match="folder inside the analysis's"):
        api.resolve(top, commits=commits)


@pytest.mark.parametrize(
    ("command", "climbing"),
    [
        ("python ../../src/x.py '{output}'", ("../../src/x.py",)),
        ("PYTHONPATH=../lib:{inputs.code}/src python -m x", ("../lib",)),
        ("python x.py --config=../c.yaml 2>../log", ("../c.yaml", "../log")),
        ("cd .. && make", ("..",)),
        ('bash -c "python ../x.py" && cat ../x.py', ("../x.py",)),
        ("python src/../x.py a/b/../../c", ()),
        ("python src/../../x.py", ("src/../../x.py",)),
        ("python {inputs.data}/../x.py {output}", ()),
        ("/usr/bin/env python /opt/../x.py", ()),
        ("awk '{{print $1}}' x | seq 1..3 > ...", ()),
    ],
)
def test_a_command_names_a_path_outside_its_folder_where_it_climbs_out(
    tmp_path: Path, command: str, climbing: tuple[str, ...]
) -> None:
    """A path climbs out of the folder the recipe runs in where its `..` outnumber the folders
    before them. A path from a placeholder starts elsewhere, and an absolute path names no folder of
    the analysis. Each one that climbs out is named in the note on its command, once."""
    files = {"astra.yaml": CLIMBING % command, "data/code.txt": "1\n", "data/data.txt": "2\n"}
    top = repository(tmp_path, files)
    assert api.validate(top).diagnostics == ()
    found = noted(api.resolve(top), "CODE_OUTSIDE_ANALYSIS")
    named = "; ".join(f"`{path}`, outside its analysis's folder" for path in climbing)
    assert [note.message for note in found] == (
        [f"the command names {named}: {RULE}"] if climbing else []
    )


def test_each_command_that_names_a_path_outside_its_folder_is_noted(tmp_path: Path) -> None:
    """`first`'s command names `../lib`, outside the root's folder, and `second`'s names
    `sub/second.py`, inside `sub`, which holds an `astra.yaml` of its own, declared or not. Each
    is noted at the command, under `CODE_OUTSIDE_ANALYSIS`, a `SHOULD` a runner holds a recipe
    to, so a warning; `third`'s `src/third.py` is the root's own."""
    files = {
        "astra.yaml": NOTED.replace("python src/second.py", "python ./sub/second.py"),
        "data/input1.csv": "1\n",
        "sub/astra.yaml": MINIMAL,
    }
    top = repository(tmp_path, files)
    analysis = api.resolve(top)
    found = noted(analysis, "CODE_OUTSIDE_ANALYSIS")
    assert found == list(analysis.notes)
    assert [(note.level, note.location.pointer) for note in found] == [
        ("warning", "/outputs/first/recipe/command"),
        ("warning", "/outputs/second/recipe/command"),
    ]
    assert [note.message for note in found] == [
        f"the command names `../lib`, outside its analysis's folder: {RULE}",
        f"the command names `./sub/second.py`, inside `sub`, which holds an analysis of its own: "
        f"{RULE}",
    ]


BUILDS = {
    "astra.yaml": """\
spec_version: "0.1.0"
inputs:
  input1: {path: data/input1.csv}
decisions:
  decision1:
    options: {a: {}, b: {}}
outputs:
  result:
    type: metric
    format: json
    decisions: [decision1]
    recipe:
      command: python make.py '{decisions.decision1}' '{output}'
  other:
    type: metric
    format: json
    inputs: [sub.read]
    recipe:
      command: python ../tools/other.py '{inputs.sub.read}' '{output}'
universes:
  u1: {decisions: {decision1: a}}
""",
    "data/input1.csv": "1\n",
    "sub/astra.yaml": """\
spec_version: "0.1.0"
analyses:
  paper: {path: ..}
outputs:
  read:
    type: metric
    format: json
    inputs: [paper.input1, paper.result#u1]
    recipe:
      command: python read.py '{inputs.paper.input1}' '{inputs.paper.result#u1}' '{output}'
  aside:
    type: metric
    format: json
    inputs: [inner.pinned]
    recipe:
      command: python aside.py '{inputs.inner.pinned}' '{output}'
""",
    "sub/inner/astra.yaml": """\
spec_version: "0.1.0"
analyses:
  paper: {path: ../..}
outputs:
  pinned:
    type: metric
    format: json
    inputs: [paper.result#u1]
    recipe:
      command: python ../pinned.py '{inputs.paper.result#u1}' '{output}'
""",
}
"""`sub` reads from the root, the analysis above it, which reads `sub`'s `read` in turn. `sub`'s
`aside` reads `inner`'s `pinned`, and the root names neither. A command of the root's and one
of `inner`'s climb out of their folders."""


def test_the_notes_are_on_every_analysis_read_as_the_root_is(tmp_path: Path) -> None:
    """A command naming a path outside its analysis is noted in every analysis read as the
    root is, `inner`'s, which the root never names, as the root's own. Each names its file from
    the top of the repository, whichever folder is asked for. `aside` and `pinned`, which the
    root never reads, are in scope, and nothing is said of them."""
    sub = repository(tmp_path, BUILDS) / "sub"
    analysis = api.resolve(sub)
    assert [(note.code, note.location.file, note.location.pointer) for note in analysis.notes] == [
        ("CODE_OUTSIDE_ANALYSIS", "astra.yaml", "/outputs/other/recipe/command"),
        ("CODE_OUTSIDE_ANALYSIS", "sub/inner/astra.yaml", "/outputs/pinned/recipe/command"),
    ]
    assert analysis.notes == api.resolve(sub.parent).notes
    assert {"sub.aside", "sub.inner.pinned"} <= set(ids(analysis))


def test_a_command_gives_each_path_from_the_folder_its_recipe_runs_in(tmp_path: Path) -> None:
    """Asked for `sub`, the root is the analysis above it, in `..`. `read` reads the root's
    input and its `result` in `u1`, which is kept in the root's folder: the model gives where
    each is kept from `sub`'s folder, and each command gives its paths from the folder its
    recipe runs in, `read`'s from `sub`'s and `result`'s and `other`'s from the root's.
    `inner`'s `pinned` and `sub`'s `aside`, which the root never reads, are built as the rest
    are, each from its own folder."""
    sub = repository(tmp_path, BUILDS) / "sub"
    analysis = api.resolve(sub)
    assert [(each.key, each.folder, dict(each.declares)) for each in analysis.analyses] == [
        ("", "..", {}),
        ("sub", ".", {"paper": ""}),
        ("sub.inner", "inner", {"paper": ""}),
    ]
    assert by_key(analysis)[""].inputs == (api.Input("inputs.input1", "../data/input1.csv"),)
    assert ids(analysis) == ["result#u1", "sub.read", "other", "sub.inner.pinned", "sub.aside"]
    made, read, other, pinned, aside = analysis.results
    assert (made.id, made.output, made.universe, declared_in(analysis, made).key) == (
        "result#u1",
        "outputs.result",
        "universes.u1",
        "",
    )
    assert kept(made) == (
        "result#u1",
        "../.astra/records/u1/result.json",
        "../results/u1/result.json",
    )
    assert (runs_in(analysis, made), made.command) == (
        "..",
        "python make.py 'a' 'results/u1/result.json'",
    )
    assert read.inputs == (
        api.Source("paper.input1", input="inputs.input1"),
        api.Source("paper.result#u1", result="result#u1"),
    )
    assert (read.id, kept(read)) == (
        "sub.read",
        ("read", ".astra/records/read.json", "results/read.json"),
    )
    assert (runs_in(analysis, read), read.command) == (
        ".",
        "python read.py '../data/input1.csv' '../results/u1/result.json' 'results/read.json'",
    )
    assert (other.id, runs_in(analysis, other), other.command) == (
        "other",
        "..",
        "python ../tools/other.py 'sub/results/read.json' 'results/other.json'",
    )
    assert (runs_in(analysis, pinned), pinned.file_path, pinned.command) == (
        "inner",
        "inner/results/pinned.json",
        "python ../pinned.py '../../results/u1/result.json' 'results/pinned.json'",
    )
    assert (runs_in(analysis, aside), aside.command) == (
        ".",
        "python aside.py 'inner/results/pinned.json' 'results/aside.json'",
    )


# --- insights, evidence and the model as JSON ---


CITED = """\
spec_version: "0.1.0"
label: Cited
description: An analysis whose options cite prior insights.
tags: [example]
inputs:
  input1:
    path: data/input1.csv
    label: The input
decisions:
  decision1:
    label: The decision
    rationale: Both are reasonable.
    tags: [choice]
    options:
      a:
        label: Option a
        insights: [prior1]
      b: {}
      c:
        excluded: It needs data this analysis doesn't have.
outputs:
  output1:
    type: metric
    format: json
    label: The output
    inputs: [input1]
    decisions: [decision1]
    recipe:
      command: python make.py '{inputs.input1}' '{decisions.decision1}' '{output}'
      resources: {cpus: 2, memory: 4GB}
  output2:
    type: table
    format: tar.gz
    recipe:
      command: python make.py '{output}'
universes:
  u1:
    label: The first
    decisions: {decision1: a}
prior_insights:
  prior1:
    claim: Option a is the usual choice.
    scope: The field.
    evidence:
      - doi: 10.1234/example
        version: 2
        quote: {exact: the usual choice, prefix: "is "}
        location: {value: page=3}
findings:
  finding1:
    claim: The output is what it is.
    evidence:
      - artifact: output1
        location: {value: "/value", conforms_to: "https://www.rfc-editor.org/rfc/rfc6901"}
      - artifact: output2
"""
"""An analysis with a prior insight an option cites, backed by a work, and a finding backed by
its two outputs; some elements with every optional field, and some with none."""


@pytest.fixture(scope="module")
def cited(tmp_path_factory: pytest.TempPathFactory) -> Path:
    files = {"astra.yaml": CITED, "data/input1.csv": "1\n"}
    return repository(tmp_path_factory.mktemp("cited"), files)


def test_evidence_that_cites_an_output_cites_its_results_in_scope(
    cited: Path, worked: Path, pinning: Path
) -> None:
    """Evidence that cites an output gives the id of each result in scope it cites: the one
    result of an output built once, and of an output built per universe, cited without a pin,
    its result in each of the root's universes. Evidence that cites a work cites no result. An
    option names the prior insights that support it by ref, and an insight says which kind it
    is."""
    (root,) = api.resolve(cited).analyses
    (prior,) = root.prior_insights
    (finding,) = root.findings
    assert (prior.ref, prior.kind, finding.ref, finding.kind) == (
        "prior_insights.prior1",
        "prior_insight",
        "findings.finding1",
        "finding",
    )
    assert prior.evidence == (
        api.Evidence(
            doi="10.1234/example",
            version=2,
            quote=api.TextQuoteSelector("the usual choice", prefix="is "),
            location=api.FragmentSelector("page=3"),
        ),
    )
    assert prior.evidence[0].cites is None
    assert prior.evidence[0].artifact is None
    assert [evidence.cites for evidence in finding.evidence] == [("output1#u1",), ("output2",)]
    assert [evidence.artifact for evidence in finding.evidence] == ["output1", "output2"]
    assert [
        (option.id, option.insights, option.excluded) for option in root.decisions[0].options
    ] == [
        ("a", ("prior_insights.prior1",), None),
        ("b", (), None),
        ("c", (), "It needs data this analysis doesn't have."),
    ]
    (insight,) = api.resolve(worked).analyses[0].findings
    assert [evidence.cites for evidence in insight.evidence] == [("output2",)]
    (insight,) = api.resolve(pinning).analyses[0].findings
    assert [evidence.cites for evidence in insight.evidence] == [
        ("subanalysis.output1#u1", "subanalysis.output1#u2")
    ]
    assert [evidence.artifact for evidence in insight.evidence] == ["subanalysis.output1"]


CITES_OWN = """\
findings:
  finding1:
    claim: The output depends on the decision.
    evidence: [{artifact: out}]
"""
"""A finding of `LONE`'s, which cites its `out` without a pin."""


def test_a_sub_analysiss_evidence_cites_its_output_in_each_universe_of_the_root(
    tmp_path: Path,
) -> None:
    """Results *Evidence*: evidence is bound where it is written, in a sub-analysis as in the
    root. `lone`'s finding cites its own `out`, built per universe, without a pin: it cites the
    result in each universe of the repository's root, which is where `out` is built, though
    the root names nothing of `lone`."""
    files = {
        "astra.yaml": UNREAD % {"lone": ", lone.d: a"},
        "lone/astra.yaml": LONE + CITES_OWN,
    }
    top = repository(tmp_path, files)
    assert api.validate(top).diagnostics == ()
    for asked in (top, top / "lone"):
        (finding,) = by_key(api.resolve(asked))["lone"].findings
        assert finding.ref == "lone.findings.finding1"
        assert [(evidence.artifact, evidence.cites) for evidence in finding.evidence] == [
            ("out", ("lone.out#u1", "lone.out#u2"))
        ]


def test_evidence_preserves_an_authored_universe_pin(tmp_path: Path) -> None:
    folder = repository(
        tmp_path,
        {
            "astra.yaml": CITED.replace("artifact: output1", "artifact: output1#u1"),
            "data/input1.csv": "1\n",
        },
    )
    evidence = api.resolve(folder).analyses[0].findings[0].evidence[0]
    assert (evidence.artifact, evidence.cites) == ("output1#u1", ("output1#u1",))
    assert evidence.bindings == (
        api.EvidenceBinding("universes.u1", "outputs.output1", "universes.u1", "output1#u1"),
    )


def nulls(value: Any) -> bool:
    """Whether a JSON value holds a null anywhere."""
    if isinstance(value, dict):
        return any(nulls(item) for item in value.values())
    if isinstance(value, list):
        return any(nulls(item) for item in value)
    return value is None


def test_the_model_writes_as_json_with_no_optional_field_left_null(cited: Path) -> None:
    """The model's JSON holds every field under its name, an optional one left out where it has
    no value, never null, and a list or a map that holds nothing as an empty one. A reference is
    an id, so the JSON is the whole model."""
    written = api.resolve(cited).to_json()
    assert json.loads(json.dumps(written)) == written
    assert not nulls(written)
    assert list(written) == [
        "spec_version",
        "head",
        "analyses",
        "results",
        "notes",
        "schema_version",
    ]
    assert written["schema_version"] == "astra-tools.resolved-analysis.v2"
    (root,) = written["analyses"]
    assert root == {
        "key": "",
        "folder": ".",
        "label": "Cited",
        "description": "An analysis whose options cite prior insights.",
        "tags": ["example"],
        "declares": {},
        "switches": [],
        "inputs": [
            {"ref": "inputs.input1", "path": "data/input1.csv", "label": "The input", "tags": []}
        ],
        "decisions": [
            {
                "ref": "decisions.decision1",
                "options": [
                    {
                        "id": "a",
                        "label": "Option a",
                        "tags": [],
                        "insights": ["prior_insights.prior1"],
                    },
                    {"id": "b", "tags": [], "insights": []},
                    {
                        "id": "c",
                        "tags": [],
                        "excluded": "It needs data this analysis doesn't have.",
                        "insights": [],
                    },
                ],
                "label": "The decision",
                "rationale": "Both are reasonable.",
                "tags": ["choice"],
            }
        ],
        "outputs": [
            {
                "ref": "outputs.output1",
                "type": "metric",
                "format": "json",
                "label": "The output",
                "tags": [],
                "resources": {"cpus": 2, "memory": "4GB"},
                "inputs": [{"entry": "input1", "target": "inputs.input1"}],
                "decisions": ["decisions.decision1"],
            },
            {
                "ref": "outputs.output2",
                "type": "table",
                "format": "tar.gz",
                "inputs": [],
                "tags": [],
                "decisions": [],
            },
        ],
        "prior_insights": [
            {
                "ref": "prior_insights.prior1",
                "kind": "prior_insight",
                "claim": "Option a is the usual choice.",
                "evidence": [
                    {
                        "doi": "10.1234/example",
                        "version": 2,
                        "quote": {"exact": "the usual choice", "prefix": "is "},
                        "location": {"value": "page=3"},
                    }
                ],
                "scope": "The field.",
                "tags": [],
            }
        ],
        "findings": [
            {
                "ref": "findings.finding1",
                "kind": "finding",
                "claim": "The output is what it is.",
                "evidence": [
                    {
                        "cites": ["output1#u1"],
                        "artifact": "output1",
                        "bindings": [
                            {
                                "universe": "universes.u1",
                                "output": "outputs.output1",
                                "target_universe": "universes.u1",
                                "result": "output1#u1",
                            }
                        ],
                        "location": {
                            "value": "/value",
                            "conforms_to": "https://www.rfc-editor.org/rfc/rfc6901",
                        },
                    },
                    {
                        "cites": ["output2"],
                        "artifact": "output2",
                        "bindings": [{"output": "outputs.output2", "result": "output2"}],
                    },
                ],
                "tags": [],
            }
        ],
        "universes": [
            {
                "ref": "universes.u1",
                "selection": {"decisions.decision1": "a"},
                "label": "The first",
                "tags": [],
            }
        ],
    }
    assert written["results"] == [
        {
            "id": "output1#u1",
            "output": "outputs.output1",
            "address": "output1#u1",
            "record_path": ".astra/records/u1/output1.json",
            "file_path": "results/u1/output1.json",
            "universe": "universes.u1",
            "inputs": [{"entry": "input1", "input": "inputs.input1"}],
            "command": "python make.py 'data/input1.csv' 'a' 'results/u1/output1.json'",
        },
        {
            "id": "output2",
            "output": "outputs.output2",
            "address": "output2",
            "record_path": ".astra/records/output2.json",
            "file_path": "results/output2.tar.gz",
            "inputs": [],
            "command": "python make.py 'results/output2.tar.gz'",
        },
    ]
    assert written["notes"] == []


def test_a_note_and_a_commit_write_as_json_too(tmp_path: Path) -> None:
    """A note is a diagnostic, whose location holds only what it has: no key, commit or URL for
    one in a file of the working tree. An analysis read at a commit gives the commit, and no
    repository where a local one holds it, as do its results; a result with no command has
    none in its JSON."""
    top = repository(tmp_path, {"astra.yaml": LIB})
    commit = git(top, "rev-parse", "HEAD").strip()
    repository(top, {"astra.yaml": FROM_COMMIT % commit})
    written = api.resolve(top).to_json()
    assert json.loads(json.dumps(written)) == written
    assert not nulls(written)
    assert [(each["key"], each.get("commit")) for each in written["analyses"]] == [
        ("", None),
        ("lib", {"id": commit}),
    ]
    assert {
        result["id"]: ("command" in result, result.get("commit")) for result in written["results"]
    } == {
        "lib.out#v1": (False, {"id": commit}),
        "lib.once": (False, {"id": commit}),
        "result": (False, None),
        "alone": (True, None),
    }
    (note,) = written["notes"]
    assert (note["code"], note["level"], note["related"]) == ("FALLBACK_PIN", "note", [])
    assert set(note) == {"code", "level", "message", "location", "related"}
    assert set(note["location"]) == {"file", "pointer", "line", "column"}
    assert (note["location"]["file"], note["location"]["pointer"]) == (
        "astra.yaml",
        "/outputs/result/inputs/0",
    )


def test_an_invalid_analysis_resolves_to_nothing(tmp_path: Path) -> None:
    """`api.resolve` raises InvalidAnalysisError with the report."""
    broken = WORKED_EXAMPLE.replace("{decision1: b}", "{decision1: c}")
    top = repository(tmp_path, {"astra.yaml": broken, "data/input1.csv": "1\n"})
    with pytest.raises(api.InvalidAnalysisError) as raised:
        api.resolve(top)
    assert [d.code for d in raised.value.report.diagnostics] == ["UNKNOWN_OPTION"]


def test_a_submodule_below_a_grouping_folder_of_a_tree_at_a_commit_has_a_key(
    tmp_path: Path,
) -> None:
    """`middle`, read at a commit by its URL, reads `vendor.lib.once`, where `vendor/` only
    groups and `vendor/lib` is a gitlink of its own: each folder an address takes there is a
    component of the key, so `lib` is `middle.vendor.lib`, and its result is read at the commit
    that gitlink records."""
    lib = repository(tmp_path / "lib", {"astra.yaml": LIB})
    reads = MINIMAL.replace("    recipe:", "    inputs: [vendor.lib.once]\n    recipe:")
    middle = repository(tmp_path / "middle", {"astra.yaml": reads})
    git(middle, "submodule", "add", "--quiet", lib.as_uri(), "vendor/lib")
    declared = by_url(middle, {})
    text = MINIMAL.replace("    recipe:", "    inputs: [middle.result]\n    recipe:")
    top = repository(tmp_path / "top", {"astra.yaml": text + f"analyses:\n  middle: {declared}\n"})
    resolved = api.resolve(top)
    assert [(each.key, each.commit and each.commit.id) for each in resolved.analyses] == [
        ("", None),
        ("middle", head(middle)),
        ("middle.vendor.lib", head(lib)),
    ]
    assert [result.id for result in resolved.results] == [
        "middle.vendor.lib.once",
        "middle.result",
        "result",
    ]
    assert list(api.status(top).statuses) == [result.id for result in resolved.results]
