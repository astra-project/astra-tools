# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/astra-project/astra-spec/main/docs/assets/brand/astra-compact-dark.svg"><img src="https://raw.githubusercontent.com/astra-project/astra-spec/main/docs/assets/brand/astra-compact.svg" width="28" height="28" alt=""></picture> ASTRA Python SDK and CLI

[![CI](https://github.com/astra-project/astra-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/astra-project/astra-tools/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-BSD_3--Clause-green.svg)](https://opensource.org/licenses/BSD-3-Clause)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**Which results depend on a choice you made?** Use `astra-tools` to check an [ASTRA](https://github.com/astra-project/astra-spec) analysis in the terminal and inspect its results in a Python script or notebook.

[Installation](https://github.com/astra-project/astra-spec/blob/main/docs/installation.md#python) · [Python API](https://github.com/astra-project/astra-tools/blob/main/docs/api.md) · [CLI reference](https://github.com/astra-project/astra-tools/blob/main/docs/cli.md)

## Quick start

Use Git, curl and [uv](https://github.com/astra-project/astra-spec/blob/main/docs/installation.md#install-uv). In an empty directory, make a uv project, add the SDK and CLI together and download the [Iris analysis](https://github.com/astra-project/astra-spec/blob/main/examples/iris/astra.yaml).

```bash
git init
uv init --bare
uv add astra-tools
curl -fsSLo astra.yaml https://raw.githubusercontent.com/astra-project/astra-spec/main/examples/iris/astra.yaml
uv run astra validate
uv run astra view svm_focused
```

Validation should report zero errors and warnings. Look for `--model svm` in the training command. The CLI previews the plan without running it.

## Locate the accuracy files

The Iris analysis compares a random forest with a support vector machine. Each set of choices is called a **universe**. Run this Python snippet in the same directory, with `uv run python`, to see where each universe would store its accuracy score.

```python
from astra import api

for result in api.resolve().results:
    if result.id.startswith("accuracy#"):
        print(result.id, result.places[0].file_path)
```

```text
accuracy#baseline results/baseline/accuracy.json
accuracy#svm_focused results/svm_focused/accuracy.json
```

In an analysis with recorded results, `astra status` shows which results need updating. Use `api.status()` for the same check in Python.

## Next steps

- [Start your own analysis](https://github.com/astra-project/astra-spec/blob/main/docs/getting-started.md) with `astra init`.
- [Read the report fields](https://github.com/astra-project/astra-tools/blob/main/docs/data-model.md) for validation, dependencies and provenance.
- [Install just the CLI](https://github.com/astra-project/astra-spec/blob/main/docs/installation.md#command-line) or [choose a version for older analyses](https://github.com/astra-project/astra-spec/blob/main/docs/installation.md#supported-astra-versions).

If you find the Python tools useful, [star astra-spec](https://github.com/astra-project/astra-spec) to help other researchers find ASTRA.
