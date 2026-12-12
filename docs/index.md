# Python SDK

The `astra-tools` package provides the Python module `astra.api` and the `astra` command.
Both read ASTRA 0.1 analyses from Git repositories.

| Function | What the report tells you |
| --- | --- |
| [`validate`](api.md#validate) | [`ValidationReport`](data-model.md#validationreport) lists errors and warnings in the analysis. |
| [`resolve`](api.md#resolve) | [`ResolvedAnalysis`](data-model.md#resolvedanalysis) shows results, dependencies and commands across universes. |
| [`status`](api.md#status) | [`StatusReport`](data-model.md#statusreport) shows which files are available and whether their provenance records are current. |

## Working with reports

The [Python API](api.md) returns typed objects. Use `report.to_json()` to get a dictionary
with the same fields the CLI and TypeScript SDK use. See the [data model](data-model.md)
for field definitions, relationships and example JSON.

The [CLI reference](cli.md) covers commands, options and exit codes.
For a single report, use `astra validate astra.yaml --json`, `astra info --json` or
`astra status --json`. Without a file argument, `astra validate --json` returns a list
of reports, one per repository.

## Building results

The SDK resolves recipes without executing them. A [runner](api.md#a-runner-in-brief)
chooses which results to build, runs the commands and calls
[`write_records`](api.md#write_records) to record the inputs, environment and output of each run.
