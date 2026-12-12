# Contributing to the ASTRA Python SDK and CLI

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
