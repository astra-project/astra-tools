# Python API

Import the functions, [data classes](data-model.md) and [exceptions](#errors) from `astra.api`.

```python
from astra import api
```

| Function | What it does | Returns |
| --- | --- | --- |
| [`validate`](#validate) | Collect diagnostics | [`ValidationReport`](data-model.md#validationreport) |
| [`resolve`](#resolve) | Resolve results and their dependencies | [`ResolvedAnalysis`](data-model.md#resolvedanalysis) |
| [`status`](#status) | Check records and file availability | [`StatusReport`](data-model.md#statusreport) |
| [`init_analysis`](#init_analysis) | Create a missing `astra.yaml` | `None` |
| [`write_records`](#write_records) | Write a provenance record | `None` |
| [`paper`](#paper) | Look up a cached paper | [`Paper`](data-model.md#paper) or `None` |
| [`add_paper`](#add_paper) | Add a paper to the cache | [`Paper`](data-model.md#paper) |
| [`verify_quote`](#verify_quote) | Locate a quote in a cached paper | [`QuoteStatus`](data-model.md#quotestatus) |

## Reading an analysis

`validate`, `resolve` and `status` accept a directory as `path`, defaulting to the current
directory. From anywhere in a Git working tree, including a sub-analysis, they start
at the repository's root `astra.yaml`. They follow each declaration in the working tree
or at its specified commit.

Remote commits are cached on first use. Set `offline=True` to use only local and cached
commits. None of these functions executes recipes.

All three can raise [`NoAnalysisError`, `GitError` or `CacheError`](#errors), or
`OSError` if a file cannot be read. An `astra.yaml` outside Git produces a
`NOT_IN_REPOSITORY` diagnostic. A repository with no root `astra.yaml` produces
`MISSING_TOP_ANALYSIS`.

## `validate`

```python
def validate(path=None, *, offline=False) -> ValidationReport
```

Returns a [diagnostic](data-model.md#diagnostic) for each parse, schema or validation
rule the analysis breaks. A failed `MUST` rule sets `report.valid` to `False`.
Warnings alone leave it `True`.

```python
report = api.validate("my-analysis")
for diagnostic in report.diagnostics:
    at = diagnostic.location
    print(f"{at.file}:{at.line} {diagnostic.level} {diagnostic.code} {diagnostic.message}")
```

## `resolve`

```python
def resolve(path=None, *, offline=False, commits=None) -> ResolvedAnalysis
```

Returns every declared analysis, each universe's selections and the results in
dependency order. Each result identifies its inputs, file location and rendered
command when available. `head` identifies the repository's current commit.

Both `resolve` and `status` validate the analysis first. If it breaks a `MUST` rule,
they raise [`InvalidAnalysisError`](#errors) with the validation report in `error.report`.

```python
analysis = api.resolve("my-analysis")
for result in analysis.results:
    print(result.id, result.places[0].file_path, result.command)
```

### Files from another commit

A working-tree recipe that reads a file from a pinned commit has no rendered
command by default. To render it, tell the resolver where your runner stages those files.

```python
analysis = api.resolve("my-analysis", commits=".runner/commits")
```

Each historical input now appears in the command at a path relative to the recipe's folder.
The runner must supply the file at `<commits>/<commit id>/<path in the commit>`
under the repository root. `commits` must be a relative path strictly below that root
or `resolve` raises `ValueError`. Results from a pinned commit remain read-only
and have no command.

## `status`

```python
def status(path=None, *, offline=False) -> StatusReport
```

Look up a [status](data-model.md#status) by result ID. Its `state` tells you
whether the provenance record still holds. Its [`bytes`](data-model.md#bytes)
field reports whether the recorded content is available. A result can be
`unchanged` even when its bytes are `absent`.

```python
report = api.status("my-analysis")
for result_id, status in report.statuses.items():
    print(result_id, status.state, status.bytes, [item.code for item in status.why])

for ref, content in report.inputs.items():
    if content.state == "absent":
        print(f"{ref} needs fetching with {content.kept_by}")
```

The checker reads each result in the working tree or at its declared commit.
It also checks [evidence](data-model.md#evidencestatus) that cites outputs in the
working tree's insights. An analysis pinned to a commit is responsible for
checking its own evidence.

The SDK reads Git LFS and git-annex stand-ins without downloading the content they
represent. A SHA-256 digest in the stand-in is enough to compare input content.
For other git-annex backends such as MD5E, fetch the input before comparing it.

### Reading both reports

Use `resolve` to look up the results named by `status`. Each call reads the
working tree separately. Compare the two commits before joining the reports.

```python
folder = "."
analysis = api.resolve(folder)
report = api.status(folder)
if report.head != analysis.head:
    raise RuntimeError("The repository moved between reads. Read both reports again.")
```

Matching commits cannot detect uncommitted changes between reads.
A runner can avoid this ambiguity by working in a clean checkout.

## `init_analysis`

```python
def init_analysis(directory) -> None
```

Creates `directory` if necessary and writes a minimal `astra.yaml` with a
`spec_version` and a label. An existing `astra.yaml` is left untouched.
Use [`astra init`](cli.md#astra-init) to also create a `.gitignore` and initialise
a Git repository where needed.

Raises `OSError` where the file can't be written.

## `write_records`

```python
def write_records(folder, result, content_hash, size, generated_by, *, at_top=False) -> None
```

Records a result as a run made it. `folder` is a folder of the analysis's repository, its
top or any folder below it, `result` a [`Result`](data-model.md#result) of its resolved
analysis, `content_hash` and `size` the hash
(`sha256:<hex>`) and size of the bytes the recipe made, and `generated_by` the run, a
[`Generation`](data-model.md#generation).

A [`ProvenanceRecord`](data-model.md#provenancerecord) is written at the result's place, in
the folder of its output's analysis, with the place's address. It is JSON with sorted keys,
written to a temporary file and moved into place.

What a record says is the runner's to find out, and true of its run: this function hashes no
file and reads no checkout.

A runner that already knows the top of the tree it writes in can pass that folder as `folder`,
with `at_top=True`. The record is then placed relative to it, without running git.

Raises `ValueError`, and writes nothing, where:

- `result` is a result from a commit (it has a `commit`): it is never built, and its place
  isn't in the working tree;
- the record would be invalid: `generated_by` hasn't one item of `inputs` for each entry the
  result's output lists, or a field hasn't the form the record schema asks for.

Raises [`GitError`](#errors) where git can't be run, and `OSError` where a record can't be
written.

## Papers

The paper functions are apart from the rest. They aren't functions of an analysis's files: the
paper cache is a folder of this machine, `add_paper` uses the network, and matching a quote
against a PDF's text is astra-tools' own, as the specification has no rule on it.

A paper is kept under its DOI as it was given and, where one was given, its version. The
lookup is exact: `version=7` and no version are two papers.

All three raise [`CacheError`](#errors) where the cache can't be used.

### `paper`

```python
def paper(doi, *, version=None) -> Paper | None
```

The paper of `doi` in the paper cache, at `version` where evidence gives one; `None` where it
isn't there.

### `add_paper`

```python
def add_paper(doi, *, version=None, pdf=None) -> Paper
```

Puts the paper of `doi` in the cache, and returns it. With `pdf`, the PDF at that path is kept.
With none, an arXiv DOI (`10.48550/arXiv.<id>`) is downloaded from arXiv, at `version` where
one is given; no other paper is downloaded. A paper already in the cache is returned as it is.

Raises [`PaperError`](#errors) where no PDF can be got or the file isn't a PDF, and `OSError`
where `pdf` can't be read.

### `verify_quote`

```python
def verify_quote(doi, quote, *, version=None, location=None) -> QuoteStatus
```

Whether `quote`, a [`TextQuoteSelector`](data-model.md#textquoteselector), is in the cached
paper of `doi`. With `location`, a [`FragmentSelector`](data-model.md#fragmentselector) that
gives a page of a PDF (`page=6`), the quote is to be on that page. The arguments are the fields
of an [`Evidence`](data-model.md#evidence), so one from a resolved analysis passes straight in:

```python
analysis = api.resolve("my-analysis")
for each in analysis.analyses:
    for insight in each.prior_insights:
        for evidence in insight.evidence:
            if evidence.doi and evidence.quote:
                status = api.verify_quote(
                    evidence.doi,
                    evidence.quote,
                    version=evidence.version,
                    location=evidence.location,
                )
                print(insight.ref, status.state, status.page)
```

The match allows for what extracting a PDF's text changes, and a quote's `prefix` or `suffix`
tells one passage from another like it. A paper that isn't in the cache is a state of the
status, `no_paper`, not an error.

Raises [`PaperError`](#errors) where the PDF's text can't be read.

## Errors

| Error | Raised where |
|---|---|
| `NoAnalysisError` | A path isn't a folder, or a folder in no repository holds no `astra.yaml` |
| `InvalidAnalysisError` | The analysis breaks a `MUST`, so it has no resolved analysis and no statuses. Its `report` attribute is the [`ValidationReport`](data-model.md#validationreport) |
| `GitError` | git can't be run |
| `CacheError` | The cache can't be used where the environment puts it |
| `PaperError` | A paper can't be put in the cache, or its PDF's text can't be read |

## A runner, in brief

This example runs the [example analysis](data-model.md#example) from its repository
root. It builds results in dependency order, skips unchanged results and records each run.
Use a trusted analysis with local inputs and scripts that create their output directories.
A production runner must also enforce a clean checkout and record the actual environment.

```python
import hashlib
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from astra import api


def digest(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return f"sha256:{hashlib.sha256(data).hexdigest()}", len(data)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


folder = Path(".")
analysis = api.resolve(folder)
report = api.status(folder)
if analysis.head is None or report.head != analysis.head:
    raise SystemExit("the repository has no commit, or moved between the two readings")
analyses = {each.key: each for each in analysis.analyses}
inputs = {each.ref: each for one in analysis.analyses for each in one.inputs}
results = {each.id: each for each in analysis.results}

for result in analysis.results:  # each comes after every result it reads
    if report.statuses[result.id].state == "unchanged" or result.command is None:
        continue  # up to date, or not built from the working tree alone
    # What each entry reads: an input's file, or another result's bytes.
    read = []
    for source in result.inputs:
        if source.input is not None:
            path = inputs[source.input].path
        else:
            path = results[source.result].places[0].file_path
        read.append(api.RecordedInput(source.entry, *digest(folder / path)))
    # The recipe runs in the folder of the analysis its output belongs to.
    owner = analyses[".".join(result.output.split(".")[:-2])]
    started = now()
    subprocess.run(result.command, shell=True, cwd=folder / owner.folder, check=True)
    generation = api.Generation(
        commit=analysis.head,
        environment=api.Environment("urn:example:python-3.13"),
        runner=api.Runner("example-runner", "0.1.0"),
        inputs=tuple(read),
        started=started,
        finished=now(),
    )
    api.write_records(folder, result, *digest(folder / result.places[0].file_path), generation)
```

After it, `astra status` reads the record back:

```console
$ astra status
fit#baseline  unchanged  present  .astra/records/baseline/fit.json.json
  made in urn:example:python-3.13 by example-runner 0.1.0
1 result(s), 1 unchanged, 0 stale, 0 missing; 0 absent
```
