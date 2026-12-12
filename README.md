# astra-tools

[![CI](https://github.com/astra-project/astra-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/astra-project/astra-tools/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-BSD_3--Clause-green.svg)](https://opensource.org/licenses/BSD-3-Clause)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

The Python SDK and CLI for [ASTRA](https://astra-spec.org/) 0.1.
Use `astra` in the terminal or import `astra.api` to validate an analysis,
inspect its results across universes and check their provenance.

## Install

Use Python 3.11 or later and Git. For the CLI alone, install the package with
[uv](https://docs.astral.sh/uv/).

```bash
uv tool install 'astra-tools==0.3.0rc5'
astra validate
```

For Python, install the package in your project environment with
`python -m pip install 'astra-tools==0.3.0rc5'`. This also provides the CLI.
For ASTRA 0.0 files use astra-tools 0.2 with astra-spec 0.0.

## Python API

Run this in an analysis repository to list the results that need attention.

```python
from astra import api

report = api.status()
for result_id, status in report.statuses.items():
    if status.state != "unchanged":
        print(result_id, status.state)
```

See the [Python API](https://github.com/astra-project/astra-tools/blob/main/docs/api.md)
for the full interface and an example runner, the
[CLI reference](https://github.com/astra-project/astra-tools/blob/main/docs/cli.md)
for command options and exit codes, and the
[data model](https://github.com/astra-project/astra-tools/blob/main/docs/data-model.md)
for report fields and JSON examples.

## Documentation

The reference pages in `docs/` are also published on the ASTRA site.
Preview and check them locally with Zensical.

```bash
uv run --frozen --group docs zensical serve    # preview at http://localhost:8000
uv run --frozen --group docs zensical build --strict
```

`tests/test_docs.py` keeps the pages in step with the code: every command and option, every
function and parameter, every class and field, and the JSON examples of the three reports and
the example runner, checked against astra-tools.

## Development

astra-tools is tested against the astra-spec release `uv.lock` installs from PyPI. The tests'
first run downloads that release's conformance suite, examples and test documents from its tag on
GitHub, and keeps them in `~/.cache/astra-tools-tests/`.

```bash
uv sync --frozen
```

The checks:

```bash
uv run --frozen pytest -q -p no:cacheprovider
uv run --frozen mypy --strict src/
uv run --frozen ruff check src/ tests/
uv run --frozen ruff format --check src/ tests/
```

[CLAUDE.md](https://github.com/astra-project/astra-tools/blob/main/CLAUDE.md) gives the
layout, the constraints the code keeps, and how to move to a new astra-spec release.

## Licence

BSD 3-Clause: see [LICENSE](https://github.com/astra-project/astra-tools/blob/main/LICENSE).
