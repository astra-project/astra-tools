# Data model

The data model is what the functions of [`astra.api`](api.md) return, and what a runner hands
back. It is defined in
[`src/astra/model/`](https://github.com/astra-project/astra-tools/tree/main/src/astra/model),
a file for each thing a function returns, and those files hold nothing else.

| File | Classes | Where they come from |
|---|---|---|
| `validation_report.py` | [`ValidationReport`](#validationreport) | `validate` returns it |
| `resolved_analysis.py` | [`ResolvedAnalysis`](#resolvedanalysis) and the classes it is made of | `resolve` returns it |
| `status_report.py` | [`StatusReport`](#statusreport), [`Status`](#status), [`EvidenceStatus`](#evidencestatus) | `status` returns it |
| `requirements.py` | [`Requirements`](#requirements) | `requirements` returns it |
| `provenance_record.py` | [`ProvenanceRecord`](#provenancerecord), [`Generation`](#generation) and its parts | a runner gives `write_records` a `Generation`; a `Status` holds the record |
| `diagnostic.py` | [`Diagnostic`](#diagnostic), [`Location`](#location) | the reports hold them |
| `paper.py` | [`Paper`](#paper), [`QuoteStatus`](#quotestatus) | the paper functions return them |

Every class is imported from `astra.api`.

## Conventions

- **Plain data.** Every class is a frozen dataclass that holds what JSON holds: text, numbers,
  true and false, lists and maps. In Python a list is a `tuple`, and a map a read-only
  mapping.
- **A reference is an id, never an object.** Where one element names another, it holds the
  other's id as text, and a reader looks it up.
- **Resolved files.** Each recipe entry gives its target by id and the location of its bytes.
- **One JSON form.** Each class writes as a JSON object that holds every field under its name.
  An optional field is left out where it has no value, and is never `null`. A list or a map is
  always there, empty or not. `ValidationReport`, `ResolvedAnalysis`, `StatusReport` and
  `Requirements` have a `to_json()` method that gives it.

In the tables below, *optional* marks a field that can have no value.

### JSON report contract

Each report carries a fixed `schema_version`: `astra-tools.validation-report.v1`,
`astra-tools.resolved-analysis.v1` or `astra-tools.status-report.v1`. This identifies the JSON format,
independently of the authored ASTRA `spec_version` and the astra-tools package version.
The field is set by the report class and adds no constructor argument.

The packaged [reports.schema.json](https://github.com/astra-project/astra-tools/blob/main/src/astra/model/reports.schema.json)
is a JSON Schema 2019-09 document. Its `$defs` contain the three report types and their nested
types; the document itself accepts any of the three reports. Other languages can consume it
without Python. It checks transport structure, not reference integrity or the rules applied
by `validate`, `resolve` and `status`. In Python, read it with:

```python
from importlib.resources import files

schema_json = files("astra.model").joinpath("reports.schema.json").read_text("utf-8")
```

Within a format version, producers may add optional fields; readers should ignore unknown
fields. Removing or renaming a field, changing its type or meaning, adding a required field,
or making an optional field required needs a new format version. Lists keep the ordering
described below; JSON object member order is not part of the interchange contract. Optional
fields remain omitted, never `null`.

Generate the schema from the Python model with
`uv run --frozen python scripts/generate-report-schema.py`; tests check it for drift.
Small, reproducible [report fixtures](https://github.com/astra-project/astra-tools/tree/main/tests/report-fixtures)
provide expected JSON for independent implementations; they supplement the specification's
validation conformance suite.

The diagrams are UML class diagrams. A filled diamond is on a class that holds another; a
hollow diamond is on a class that refers to another by its ref or id. The number beside a class
says how many, and `[0..1]` after a field marks an optional one, `[*]` a list.

## Overview

The three reports, and what they share. A status report holds none of the analysis: it names
each result by its id, and `resolve` gives the result.

```mermaid
classDiagram
  direction LR
  class ValidationReport
  class ResolvedAnalysis
  class StatusReport
  class Analysis
  class Result
  class Status
  class EvidenceStatus
  class ProvenanceRecord
  class Diagnostic
  ValidationReport *-- "*" Diagnostic : diagnostics
  ResolvedAnalysis *-- "1..*" Analysis : analyses
  ResolvedAnalysis *-- "*" Result : results
  ResolvedAnalysis *-- "*" Diagnostic : notes
  StatusReport *-- "*" Status : statuses
  StatusReport *-- "*" EvidenceStatus : evidence
  StatusReport o-- "*" Result : statuses, by id
  Status *-- "0..1" ProvenanceRecord : record
  Status *-- "*" Diagnostic : why
  EvidenceStatus *-- "*" Diagnostic : why
```

## Diagnostics

A diagnostic is a rule broken, or a note, and where. Its code is a rule's in the
specification's [table of rules](https://astra-spec.org/0.1/specification/#rules), or one of
astra-tools' own.

```mermaid
classDiagram
  direction LR
  class Diagnostic {
    code : str
    level : error, warning or note
    message : str
  }
  class Location {
    file : str
    pointer : str
    line : int [0..1]
    column : int [0..1]
    key : str [0..1]
    commit : str [0..1]
    url : str [0..1]
  }
  Diagnostic *-- "1" Location : location
  Diagnostic *-- "*" Location : related
```

### `Diagnostic`

| Field | Type | Meaning |
|---|---|---|
| `code` | `str` | The rule's code, such as `UNRESOLVED_ADDRESS` |
| `level` | `str` | `error` for a `MUST` broken, `warning` for a `SHOULD`, `note` for what breaks no rule |
| `message` | `str` | What is wrong, and where it helps, what to do |
| `location` | [`Location`](#location) | Where it is |
| `related` | list of [`Location`](#location) | Other places it concerns |

### `Location`

| Field | Type | Meaning |
|---|---|---|
| `file` | `str` | The document's path from the top of its repository |
| `pointer` | `str` | A JSON Pointer into the document; `""` for the whole file |
| `line` | `int`, optional | The line, from 1 |
| `column` | `int`, optional | The column, from 1 |
| `key` | `str`, optional | The map key or field the diagnostic names |
| `commit` | `str`, optional | The commit the file was read at, where it wasn't read in the working tree |
| `url` | `str`, optional | The repository it came from, where that is another one |

## The validation report

### `ValidationReport`

What validating an analysis found, over its whole stack.

| Field | Type | Meaning |
|---|---|---|
| `root` | `str` | The analysis's `astra.yaml`, as a location names a file |
| `valid` | `bool` | Whether no `MUST` is broken. Warnings don't make an analysis invalid |
| `diagnostics` | list of [`Diagnostic`](#diagnostic) | Each rule broken: the working tree's files first, then each commit's, each file in order of place |
| `unchecked` | list of `str` | The validator's codes this astra-tools doesn't check yet |
| `schema_version` | `str` | Always `astra-tools.validation-report.v1`; the JSON report format |

```json
{"root": "astra.yaml", "valid": true, "diagnostics": [], "unchecked": [], "schema_version": "astra-tools.validation-report.v1"}
```

## The resolved analysis

A resolved analysis is an analysis with every rule of the specification already applied. Two
rules decide what is in it.

The model holds each universe's effective selection, each result's effective inputs,
and its rendered command. It also retains authored output dependencies and switch cases
so consumers can inspect branches with no results. Universe inheritance and
recipe templates are not retained. What a file writes for people to read stays as written:
labels, descriptions, rationales, claims, quotes.

A result carries its place, the source location of each file it reads, and its command. It
carries neither the options it is made with (its output's `decisions`, looked up in its
universe's `selection`) nor the folder its recipe runs in (its output's analysis's `folder`).

### References, ids and paths

- A **ref** names an element among all the analyses of the stack: its analysis's key, the
  collection the file writes it in, and its id, joined by dots. `outputs.fit` is an output of
  the analysis at the top, and `stage.decisions.method` a decision of the sub-analysis `stage`.
- An analysis's **key** is its canonical address: the shortest address that leads to it from
  the analysis at the top, the first in alphabetical order among equals, and `""` for the
  analysis at the top itself.
- A result's **id** is its address from the analysis it belongs to (`fit#baseline`,
  `stage.fit#baseline`), after the key of that analysis and a colon where it isn't the analysis
  at the top (`stage:fit`, `upstream:fit#v1`). A result per universe belongs to the analysis
  whose universe it is in, and one result to its output's analysis.
- Every **path** is a path from the top of the repository, the analysis's folder, with `/`
  between folders and `.` for the top itself. A file of an analysis read at a commit is in that
  commit's tree, from the top of the repository it is read in. A diagnostic's location names
  its file the same way.

### The analysis and its results

```mermaid
classDiagram
  direction LR
  class ResolvedAnalysis {
    spec_version : str
    head : str [0..1]
  }
  class Analysis {
    key : str
    folder : str
  }
  class Result {
    id : str
    command : str [0..1]
  }
  class Commit {
    id : str
    repository : str [0..1]
  }
  class Place {
    address : str
    record_path : str
    file_path : str
  }
  class Source {
    entry : str
    path : str
    staged_path : str [0..1]
  }
  class Output
  class Universe
  class Input
  class Diagnostic
  ResolvedAnalysis *-- "1..*" Analysis : analyses
  ResolvedAnalysis *-- "*" Result : results
  ResolvedAnalysis *-- "*" Diagnostic : notes
  Result *-- "1" Place : places
  Result *-- "*" Source : inputs
  Result *-- "0..1" Commit : commit
  Result o-- "1" Output : output
  Result o-- "0..1" Universe : universe
  Source *-- "0..1" Commit : commit
  Source o-- Input : input
  Source o-- Result : result
```

A source has an `input` or a `result`, never both.

### What an analysis declares

```mermaid
classDiagram
  direction LR
  class Analysis {
    key : str
    folder : str
    label : str [0..1]
    description : str [0..1]
    tags : str [*]
    declares : map of id to key
  }
  class Commit {
    id : str
    repository : str [0..1]
  }
  class Input {
    ref : str
    path : str
  }
  class Decision {
    ref : str
    rationale : str [0..1]
  }
  class Option {
    id : str
    excluded : str [0..1]
  }
  class Output {
    ref : str
    type : str
    format : str
  }
  class Resources {
    cpus : float [0..1]
    memory : str [0..1]
    time_limit : str [0..1]
    disk : str [0..1]
    gpus : int [0..1]
  }
  class Universe {
    ref : str
    selection : map of decision to option
  }
  Analysis *-- "0..1" Commit : commit
  Analysis *-- "*" Input : inputs
  Analysis *-- "*" Decision : decisions
  Analysis *-- "*" Output : outputs
  Analysis *-- "*" Universe : universes
  Analysis o-- "*" Analysis : declares
  Decision *-- "1..*" Option : options
  Output *-- "0..1" Resources : resources
  Output o-- "*" Decision : decisions
  Universe o-- "*" Decision : selection
  Universe o-- "*" Option : selection
```

`Input`, `Decision`, `Option`, `Output` and `Universe` also have a `label`, a `description` (a
`rationale`, for a decision) and `tags`, left out of the diagram.

### Insights and evidence

```mermaid
classDiagram
  direction LR
  class Analysis
  class Insight {
    ref : str
    kind : prior_insight or finding
    claim : str
    scope : str [0..1]
  }
  class Evidence {
    doi : str [0..1]
    version : int [0..1]
  }
  class TextQuoteSelector {
    exact : str
    prefix : str [0..1]
    suffix : str [0..1]
  }
  class FragmentSelector {
    value : str
    conforms_to : str [0..1]
  }
  class Option
  class Result
  Analysis *-- "*" Insight : prior_insights
  Analysis *-- "*" Insight : findings
  Insight *-- "1..*" Evidence : evidence
  Evidence *-- "0..1" TextQuoteSelector : quote
  Evidence *-- "0..1" FragmentSelector : location
  Evidence o-- "*" Result : cites
  Option o-- "*" Insight : insights
```

### `ResolvedAnalysis`

| Field | Type | Meaning |
|---|---|---|
| `spec_version` | `str` | The `spec_version` of the analysis at the top |
| `head` | `str`, optional | The commit the repository is on, as HEAD names it; none where it has no commit yet |
| `analyses` | list of [`Analysis`](#analysis) | The analysis at the top, then each it declares, directly or not, by key |
| `results` | list of [`Result`](#result) | The results, each after every result it reads |
| `notes` | list of [`Diagnostic`](#diagnostic) | What an author may want to tidy, which breaks no rule |
| `schema_version` | `str` | Always `astra-tools.resolved-analysis.v1`; the JSON report format |

The notes are `UNPLANNED_OUTPUT`, an output of the working tree with no result in any universe,
and `NOT_BUILT`, an output with no result in a universe, as a switch has no case there, both at
the level `note`, and the runner rule `CODE_OUTSIDE_ANALYSIS`, a warning.

`head` names the commit, not the files: the analysis is read in the working tree, so where a
file is edited and not committed, two readings at the same `head` can differ. A
[`StatusReport`](#statusreport) has the same field, so a reader that asked for both can tell
that nothing was committed between the two.

### `Analysis`

One analysis of the stack, with what it declares.

| Field | Type | Meaning |
|---|---|---|
| `key` | `str` | Its canonical address; `""` for the analysis at the top |
| `folder` | `str` | Its folder; `.` for the analysis at the top |
| `commit` | [`Commit`](#commit), optional | The commit it is read at; none for one in the working tree |
| `label` | `str`, optional | |
| `description` | `str`, optional | |
| `tags` | list of `str` | |
| `declares` | map of `str` to `str` | Each declaration's id, and the key of the analysis it reaches |
| `inputs` | list of [`Input`](#input) | |
| `decisions` | list of [`Decision`](#decision) | |
| `outputs` | list of [`Output`](#output) | |
| `prior_insights` | list of [`Insight`](#insight) | |
| `findings` | list of [`Insight`](#insight) | |
| `universes` | list of [`Universe`](#universe) | |
| `switches` | list of [`Switch`](#switch), optional | Authored switches, including cases no result reads; absent in older reports |

### `Commit`

The commit an analysis is read at.

| Field | Type | Meaning |
|---|---|---|
| `id` | `str` | The commit's full id |
| `repository` | `str`, optional | The URL of another repository; none for the working tree's |

### `Input`

A file an analysis reads.

| Field | Type | Meaning |
|---|---|---|
| `ref` | `str` | |
| `path` | `str` | The file's path |
| `label` | `str`, optional | |
| `description` | `str`, optional | |
| `tags` | list of `str` | |

### `Decision`

A choice an analysis makes, between its options.

| Field | Type | Meaning |
|---|---|---|
| `ref` | `str` | |
| `options` | list of [`Option`](#option) | |
| `label` | `str`, optional | |
| `rationale` | `str`, optional | |
| `tags` | list of `str` | |

### `Option`

One of a decision's options.

| Field | Type | Meaning |
|---|---|---|
| `id` | `str` | |
| `label` | `str`, optional | |
| `description` | `str`, optional | |
| `tags` | list of `str` | |
| `excluded` | `str`, optional | Why it is excluded: such an option is never selected |
| `insights` | list of `str` | The prior insights that support it, by ref |

### `AuthoredReference`

An authored address resolved to a canonical target, without evaluating switches.

| Field | Type | Meaning |
| --- | --- | --- |
| `entry` | `str` | The address as written, including any pin |
| `target` | `str` | Canonical input, output or switch ref |
| `universe` | `str`, optional | The canonical universe named by the pin, when resolved |

### `Switch`

A separate authored graph node, never a result or a concrete output.

| Field | Type | Meaning |
| --- | --- | --- |
| `ref` | `str` | Canonical ref in the `switches` collection |
| `decision` | `str` | Canonical decision ref |
| `cases` | map of `str` to [`AuthoredReference`](#authoredreference) | All authored cases keyed by option ID, including inactive branches |

### `EvidenceBinding`

One evaluation of artifact evidence, which cites an output: `output` is always set, and is
optional only for older reports. A target can exist without a result. `cites` remains the ordered unique
list of result IDs in these bindings. A pinned artifact has one binding in its pinned
universe; consumers must retain that binding regardless of their current selection.

| Field | Type | Meaning |
| --- | --- | --- |
| `universe` | `str`, optional | Evaluation universe, or the artifact's pin; absent for universe-independent evidence |
| `output` | `str`, optional | Effective canonical output ref |
| `target_universe` | `str`, optional | Effective output universe after following pins; absent for an output with one result |
| `result` | `str`, optional | The id of the target's result, where it has one |

```mermaid
classDiagram
  Analysis *-- Switch
  Switch *-- AuthoredReference
  Output *-- AuthoredReference
  Evidence *-- EvidenceBinding
```

### `Output`

What an analysis declares it makes. A switch isn't one: where a file writes a switch, each
result that reads it names what it reads there, in its `inputs`.

| Field | Type | Meaning |
|---|---|---|
| `ref` | `str` | |
| `type` | `str` | `metric`, `figure`, `table`, `data` or `report` |
| `format` | `str` | The file format, such as `json` |
| `label` | `str`, optional | |
| `description` | `str`, optional | |
| `tags` | list of `str` | |
| `resources` | [`Resources`](#resources), optional | What its recipe asks for |
| `decisions` | list of `str` | The decisions it is made with, by ref |
| `inputs` | list of [`AuthoredReference`](#authoredreference), optional | Authored dependencies in input order, including outputs with no result; absent in older reports |

### `Resources`

What a recipe asks for.

| Field | Type | Meaning |
|---|---|---|
| `cpus` | `float`, optional | |
| `memory` | `str`, optional | |
| `time_limit` | `str`, optional | |
| `disk` | `str`, optional | |
| `gpus` | `int`, optional | |

### `Insight`

A claim backed by evidence: what an analysis builds on, or what it concludes.

| Field | Type | Meaning |
|---|---|---|
| `ref` | `str` | |
| `kind` | `str` | `prior_insight` or `finding` |
| `claim` | `str` | |
| `evidence` | list of [`Evidence`](#evidence) | |
| `label` | `str`, optional | |
| `description` | `str`, optional | |
| `scope` | `str`, optional | |
| `tags` | list of `str` | |

### `Evidence`

What a claim rests on: a work, by its `doi`, or the results of an output, in `cites`.

| Field | Type | Meaning |
|---|---|---|
| `doi` | `str`, optional | The work's DOI |
| `version` | `int`, optional | The work's version |
| `cites` | list of `str`, optional | For evidence that cites an output, the id of each result it cites; empty where the output has no result |
| `quote` | [`TextQuoteSelector`](#textquoteselector), optional | |
| `location` | [`FragmentSelector`](#fragmentselector), optional | |
| `artifact` | `str`, optional | The artifact address as authored, scoped to the analysis containing the insight |
| `bindings` | list of [`EvidenceBinding`](#evidencebinding), optional | Artifact evaluations before aggregating `cites`; absent for DOI evidence and older reports |

`artifact` preserves the authored address and any `#universe` pin. It remains present when
`cites` is empty, so a reader can identify what the author cited even where it has no result.
It is an authored address, not a canonical ref. Evidence citing a DOI has no `artifact`.

### `TextQuoteSelector`

A passage quoted exactly.

| Field | Type | Meaning |
|---|---|---|
| `exact` | `str` | The passage |
| `prefix` | `str`, optional | The text just before it |
| `suffix` | `str`, optional | The text just after it |

### `FragmentSelector`

A place in a work or an output, as a fragment identifier.

| Field | Type | Meaning |
|---|---|---|
| `value` | `str` | The fragment identifier, such as `page=6` |
| `conforms_to` | `str`, optional | The syntax it follows, as an IRI |

### `Universe`

A universe of an analysis, with the option it selects for each decision.

| Field | Type | Meaning |
|---|---|---|
| `ref` | `str` | |
| `selection` | map of `str` to `str` | A decision's ref, and the id of the option selected, for each decision, as the specification gives them |
| `label` | `str`, optional | |
| `description` | `str`, optional | |
| `tags` | list of `str` | |

### `Result`

A result: one output, in one universe or once.

The results are the analysis's results as the specification gives them: each output of the
working tree, in each universe of the analysis at the top where it has a result, or once; and
the results from a commit that those read, or that the working tree's evidence cites. An output
of the working tree with no result in any universe is named in the notes.

| Field | Type | Meaning |
|---|---|---|
| `id` | `str` | |
| `output` | `str` | Its output, by ref |
| `places` | list of [`Place`](#place) | Where it is kept: one place, in the folder of its output's analysis |
| `universe` | `str`, optional | Its universe, by ref; none for an output with one result |
| `inputs` | list of [`Source`](#source) | One for each entry of its output's `inputs`, in order |
| `command` | `str`, optional | Its recipe's command as it runs, in the folder of its output's analysis, with each path relative to that folder |
| `commit` | [`Commit`](#commit), optional | The commit whose tree its places are in, where the analysis it belongs to is read at one; none for a result whose places are in the working tree |

A result has no `command` where it isn't built from the working tree alone: a result of an
analysis read at a commit, or one that reads a file at a commit, unless
[`resolve`](api.md#files-from-another-commit) was given the folder a runner puts such files in.

A result with a `commit` is a result from a commit: it is never built, its record is the one
at that commit, and `write_records` refuses it.

### `Place`

Where a result is kept: in the folder of its output's analysis, its record at
`.astra/records/{universe}/{id}.{format}.json` and its bytes at `results/{universe}/{id}.{format}`,
where `{id}` is its output's id, each without `{universe}/` for an output with one result.

| Field | Type | Meaning |
|---|---|---|
| `address` | `str` | Its output's id, then `#` and the universe's id for a result per universe |
| `record_path` | `str` | Where its record goes |
| `file_path` | `str` | The result's file, where its bytes go. A stand-in may be there in their place: its [`Status`](#status) says |

### `Source`

What one entry of an output's `inputs` reads for a result: an input, or another result, through
any pin and the case each switch on the way takes. It has `input` or `result`, never both.

| Field | Type | Meaning |
|---|---|---|
| `entry` | `str` | The entry, as the output's `inputs` writes it |
| `path` | `str` | The file's path from the root of its source repository |
| `input` | `str`, optional | The input it reads, by ref |
| `result` | `str`, optional | The result it reads, by id |
| `commit` | [`Commit`](#commit), optional | The revision and repository that hold the file. Omitted for working-tree reads |
| `staged_path` | `str`, optional | The destination relative to the project root when a working-tree recipe reads a historical file and the caller supplies `commits` |

### Example

For this analysis:

```yaml
spec_version: "0.1.0"
label: Example
inputs:
  catalog: {path: data/catalog.csv}
decisions:
  method:
    options: {ols: {}, robust: {}}
outputs:
  fit:
    type: metric
    format: json
    inputs: [catalog]
    decisions: [method]
    recipe:
      command: python fit.py {inputs.catalog} {decisions.method} {output}
universes:
  baseline:
    decisions: {method: ols}
```

`resolve` gives:

```json
{
  "spec_version": "0.1.0",
  "head": "b0e28a260c752e8060197b5f788086c53233cb4f",
  "analyses": [
    {
      "key": "",
      "folder": ".",
      "label": "Example",
      "tags": [],
      "declares": {},
      "inputs": [
        {
          "ref": "inputs.catalog",
          "path": "data/catalog.csv",
          "tags": []
        }
      ],
      "decisions": [
        {
          "ref": "decisions.method",
          "options": [
            {
              "id": "ols",
              "tags": [],
              "insights": []
            },
            {
              "id": "robust",
              "tags": [],
              "insights": []
            }
          ],
          "tags": []
        }
      ],
      "outputs": [
        {
          "ref": "outputs.fit",
          "type": "metric",
          "format": "json",
          "tags": [],
          "decisions": [
            "decisions.method"
          ],
          "inputs": [
            {
              "entry": "catalog",
              "target": "inputs.catalog"
            }
          ]
        }
      ],
      "prior_insights": [],
      "findings": [],
      "universes": [
        {
          "ref": "universes.baseline",
          "selection": {
            "decisions.method": "ols"
          },
          "tags": []
        }
      ],
      "switches": []
    }
  ],
  "results": [
    {
      "id": "fit#baseline",
      "output": "outputs.fit",
      "places": [
        {
          "address": "fit#baseline",
          "record_path": ".astra/records/baseline/fit.json.json",
          "file_path": "results/baseline/fit.json"
        }
      ],
      "universe": "universes.baseline",
      "inputs": [
        {
          "entry": "catalog",
          "path": "data/catalog.csv",
          "input": "inputs.catalog"
        }
      ],
      "command": "python fit.py data/catalog.csv ols results/baseline/fit.json"
    }
  ],
  "notes": [],
  "schema_version": "astra-tools.resolved-analysis.v1"
}
```

## The status report

A status report says how the results of an analysis stand: one status for each result of the
resolved analysis, with the records and bytes that are in the working tree. It holds none of
the analysis itself. Each status is under its result's id, and `resolve` gives the result.

A result is `unchanged` where it has a record at its place and nothing it is made from has
changed since the commit the record names; `stale` where something has; and `missing` where its
place has no record that is the result's own.

Separately, the report says where the [bytes](#bytes) of each result and of each input are:
`present` where reading the file gives its content, and `absent` otherwise. A result's state
doesn't depend on its bytes, so a clone that hasn't fetched what a large-file tool keeps reads
as up to date, with those bytes `absent`.

```mermaid
classDiagram
  direction LR
  class StatusReport {
    head : str [0..1]
  }
  class Status {
    state : unchanged, stale or missing
    stale_inputs : entry [*]
  }
  class Bytes {
    state : present or absent
    kept_by : str [0..1]
  }
  class EvidenceStatus {
    insight : ref
    index : int
    state : unchanged, stale or missing
  }
  class ProvenanceRecord
  class Result
  class Input
  class Diagnostic
  class Insight
  StatusReport *-- "*" Status : statuses, by result id
  StatusReport *-- "*" EvidenceStatus : evidence
  StatusReport *-- "*" Bytes : inputs, by input ref
  StatusReport o-- "*" Result : statuses, by id
  StatusReport o-- "*" Input : inputs, by ref
  Status *-- "0..1" Bytes : bytes
  Status *-- "0..1" ProvenanceRecord : record
  Status *-- "*" Diagnostic : why
  EvidenceStatus *-- "*" Diagnostic : why
  EvidenceStatus o-- "1" Insight : insight
```

### `StatusReport`

| Field | Type | Meaning |
|---|---|---|
| `head` | `str`, optional | The commit the repository was on when it was read, as [`ResolvedAnalysis`](#resolvedanalysis) gives it |
| `statuses` | map of `str` to [`Status`](#status) | Each result's status, by the result's id, in the results' order |
| `evidence` | list of [`EvidenceStatus`](#evidencestatus) | The status of each evidence that cites an output |
| `inputs` | map of `str` to [`Bytes`](#bytes) | Where each input's content is, by the input's ref |
| `schema_version` | `str` | Always `astra-tools.status-report.v1`; the JSON report format |

### `Status`

A result's status.

| Field | Type | Meaning |
|---|---|---|
| `state` | `str` | `unchanged`, `stale` or `missing` |
| `bytes` | [`Bytes`](#bytes), optional | Where its bytes are; none for a result of an analysis read at a commit that no recipe reads |
| `record` | [`ProvenanceRecord`](#provenancerecord), optional | Its record, where its place holds one that is the result's |
| `why` | list of [`Diagnostic`](#diagnostic) | Each rule the result itself breaks |
| `stale_inputs` | list of `str` | Each entry of its output's `inputs` that reads a result that isn't unchanged, or one made again since with other bytes than the record gives |

A result that is `stale` with no error in `why` is stale only through what it reads. It is
unchanged again once each of those is built with the bytes its record gives for the entry,
which a runner that builds them can tell without a second check.

### `Bytes`

Whether the content of a file the analysis names is in this clone: an input's, or a result's.

| Field | Type | Meaning |
|---|---|---|
| `state` | `str` | `present` where reading the file's path gives the content; `absent` otherwise. For a result, the content is the one its record gives |
| `kept_by` | `str`, optional | The tool whose stand-in is at the path: `git-annex`, `Git LFS` or `DVC` |

`absent` with a `kept_by` means the content needs fetching, with that tool. astra-tools never
fetches: when and how is a runner's to decide.

A **stand-in** is what a large-file tool keeps in a file's place. astra-tools reads three:

| Tool | Its stand-in | The content is here when | Compared without the content |
|---|---|---|---|
| git-annex, locked file | A link at the path, into an `annex/objects` folder | The link leads to a file | Yes, for a key of a SHA-256 backend, which is the default |
| git-annex, unlocked file | A pointer file at the path, only while the content isn't fetched | The path holds the content | Yes, the same |
| Git LFS | A pointer file at the path, only while the content isn't fetched | The path holds the content | Yes |
| DVC | A `.dvc` file beside the path | A file is at the path, or a link from DVC's cache | No: it gives an MD5, and a record a SHA-256 |

So with git-annex and Git LFS, an analysis whose inputs and results aren't fetched validates,
and its results read `unchanged`. With DVC, results that aren't fetched read `unchanged` too,
but **an input kept by DVC must be pulled** for the results made from it to be compared: until
then they read `stale`. The same holds for a git-annex key of a backend other than SHA-256.

astra-tools follows a link only for a stand-in, as the operating system follows it:

- a git-annex link, to the file it leads to, where that file really is in an `annex/objects`
  folder. So a submodule or a linked worktree works, whose object store is outside its tree,
  and a link merely dressed as git-annex's leads nowhere;
- what is at the path beside a DVC file, wherever it leads, as DVC's cache can be anywhere.

A link that is no stand-in's is never followed. This favours convenience: a repository can
make `astra status` say whether a file is at a path of your machine, and whether it has a hash
the repository gives, by a link beside a `.dvc` file. It never shows a file's content. That
matters only where you run `astra` on a repository you don't trust and show its output.

`kept_by` names the stand-in that is on disk. A file whose content a tool has put in place of
its pointer, as git-annex does for an unlocked file and Git LFS always, reads as a plain file.

`ABSENT_RESULT`, a warning, is for bytes that are neither at a result's file nor stood in for
there: no file, other bytes, or a stand-in for other bytes. A stand-in for the recorded bytes
breaks no rule.

### `EvidenceStatus`

An item of evidence that cites an output, and the status it gets: the worst of the results it
cites, and `missing` where it cites none.

| Field | Type | Meaning |
|---|---|---|
| `insight` | `str` | The insight it backs, by ref |
| `index` | `int` | Which item of the insight's `evidence`, from zero |
| `state` | `str` | `unchanged`, `stale` or `missing` |
| `why` | list of [`Diagnostic`](#diagnostic) | `STALE_EVIDENCE`, where it isn't unchanged |

### Example

For the analysis above, before anything is built, `status` gives:

```json
{
  "head": "b0e28a260c752e8060197b5f788086c53233cb4f",
  "statuses": {
    "fit#baseline": {
      "state": "missing",
      "bytes": {"state": "absent"},
      "why": [
        {
          "code": "MISSING_RECORD",
          "level": "error",
          "message": "no record is at .astra/records/baseline/fit.json.json: build `fit#baseline`, and record it there",
          "location": {"file": ".astra/records/baseline/fit.json.json", "pointer": ""},
          "related": []
        }
      ],
      "stale_inputs": []
    }
  },
  "evidence": [],
  "inputs": {"inputs.catalog": {"state": "present"}},
  "schema_version": "astra-tools.status-report.v1"
}
```

## What a request requires

For a request, the results a runner asks for, `requirements` puts each result of the resolved
analysis in one of three lists, by its id: required, optional or not required
([`requirements`](api.md#requirements)). It holds no analysis and no status: `resolve` and
`status` give those. It isn't a report, so it has no `schema_version`.

```mermaid
classDiagram
  direction LR
  class Requirements {
    required : result id [*]
    optional : result id [*]
    not_required : result id [*]
  }
  class Result
  Requirements o-- "*" Result : by id
```

### `Requirements`

Each result of the analysis is in exactly one of the three lists, each in the results' order.

| Field | Type | Meaning |
|---|---|---|
| `required` | list of `str` | What the request asks for, and everything it reads, transitively |
| `optional` | list of `str` | What is neither required nor not required: the runner's choice |
| `not_required` | list of `str` | In a universe the request doesn't name, or off-branch: only a case a switch doesn't take leads to it |

For the analysis above, asking for `fit#baseline`:

```json
{"required": ["fit#baseline"], "optional": [], "not_required": []}
```

## The provenance record

A record is a runner's account of how it made a result, kept at the result's place. What it
says is the runner's to find out, and true of its run. The classes have the fields of the
specification's [record schema](https://astra-spec.org/0.1/specification/).

```mermaid
classDiagram
  direction LR
  class ProvenanceRecord {
    address : str
    content_hash : str
    size : int
    spec_version : str
  }
  class Generation {
    commit : str
    started : str [0..1]
    finished : str [0..1]
  }
  class RecordedInput {
    entry : str
    content_hash : str
    size : int
  }
  class Environment {
    iri : str
  }
  class Runner {
    id : str
    version : str
  }
  ProvenanceRecord *-- "1" Generation : generated_by
  Generation *-- "1" Environment : environment
  Generation *-- "1" Runner : runner
  Generation *-- "*" RecordedInput : inputs
```

### `ProvenanceRecord`

| Field | Type | Meaning |
|---|---|---|
| `address` | `str` | The result's address at this place |
| `content_hash` | `str` | The hash of the result's bytes, as `sha256:<hex>` |
| `size` | `int` | Their size, in bytes |
| `generated_by` | [`Generation`](#generation) | The run that made it |
| `spec_version` | `str` | The version of the specification the record is written for |

### `Generation`

A run of an output's recipe.

| Field | Type | Meaning |
|---|---|---|
| `commit` | `str` | The commit it ran from |
| `environment` | [`Environment`](#environment) | The environment it ran in |
| `runner` | [`Runner`](#runner) | The runner that ran it |
| `inputs` | list of [`RecordedInput`](#recordedinput) | What it read: one for each entry the output's `inputs` lists |
| `started` | `str`, optional | When it started, in UTC to the millisecond: `2026-10-26T14:00:00.000Z` |
| `finished` | `str`, optional | When it finished |

The times are text, as the record writes them.

### `RecordedInput`

What a recipe read through one entry of its output's `inputs`.

| Field | Type | Meaning |
|---|---|---|
| `entry` | `str` | The entry, exactly as written |
| `content_hash` | `str` | The hash of what was read |
| `size` | `int` | Its size, in bytes |

### `Environment`

The environment a recipe ran in.

| Field | Type | Meaning |
|---|---|---|
| `iri` | `str` | An IRI its runner can recreate the environment from |

### `Runner`

The runner that ran a recipe.

| Field | Type | Meaning |
|---|---|---|
| `id` | `str` | The runner's name |
| `version` | `str` | Its version |

### Example

```json
{
  "address": "fit#baseline",
  "content_hash": "sha256:2f52064dbe4ae7fa6932e26efc33bdf8c4e38b9fb958d8e34a08d51e72d0de5a",
  "generated_by": {
    "commit": "b0e28a260c752e8060197b5f788086c53233cb4f",
    "environment": {"iri": "urn:example:python-3.13"},
    "finished": "2026-11-15T10:04:22.950Z",
    "inputs": [
      {
        "content_hash": "sha256:9c6536d38fa37da58fac066342747e6d20fdace12ab5b287cf04506f2afe95b0",
        "entry": "catalog",
        "size": 4
      }
    ],
    "runner": {"id": "example-runner", "version": "0.1.0"},
    "started": "2026-11-15T10:04:22.931Z"
  },
  "size": 28,
  "spec_version": "0.1.0"
}
```

## Papers

A paper is a work that evidence cites by its DOI, kept as a PDF in the paper cache.

```mermaid
classDiagram
  direction LR
  class Paper {
    doi : str
    version : int [0..1]
    pdf_path : str
    content_hash : str
    retrieved : str
    title : str [0..1]
    authors : str [*]
    source_url : str [0..1]
  }
  class QuoteStatus {
    state : found, elsewhere, not_found or no_paper
    page : int [0..1]
  }
```

### `Paper`

| Field | Type | Meaning |
|---|---|---|
| `doi` | `str` | Its DOI, as it was added |
| `pdf_path` | `str` | Its PDF, as an absolute path |
| `content_hash` | `str` | The hash of the PDF's bytes, as `sha256:<hex>` |
| `retrieved` | `str` | When it was put in the cache, in UTC |
| `version` | `int`, optional | The version of an arXiv paper |
| `title` | `str`, optional | |
| `authors` | list of `str` | |
| `source_url` | `str`, optional | Where the PDF was got from |

### `QuoteStatus`

Whether a quote is in the paper it is said to be in.

| Field | Type | Meaning |
|---|---|---|
| `state` | `str` | `found`; `elsewhere`, in the paper but not on the page its location gives; `not_found`; or `no_paper`, where the paper isn't in the cache |
| `page` | `int`, optional | The page it is on, from 1, where it is in the paper |

```json
{"state": "found", "page": 2}
```
