"""`astra view U [PATH]`: the analysis as it is in one of its universes."""

from __future__ import annotations

from pathlib import Path

import click

from astra.cli import read


@click.command("view")
@click.argument("universe")
@click.argument("path", required=False, type=click.Path(file_okay=False, path_type=Path))
def command(universe: str, path: Path | None) -> None:
    """Show the analysis as it is in UNIVERSE, one of its universes.

    The analysis is the one at the top of the git repository that holds PATH, the current
    folder by default; a note says so where PATH is below the top. The option UNIVERSE selects
    for each decision is shown, then each of its results: its id, where its bytes go, what each
    entry of its output's inputs reads there, through any switch, and its command as it runs,
    where it reads no file at a commit. Exits 1 where the analysis breaks a MUST, which is
    shown as `astra validate` shows it, and 2 where it can't be read or has no universe
    UNIVERSE.
    """
    analysis = read(path, as_json=False, err=False).analysis
    own = {each.ref.rpartition(".")[2]: each for each in analysis.analyses[0].universes}
    if universe not in own:
        raise click.BadParameter(
            f"the analysis has no universe `{universe}`: its universes are "
            f"{', '.join(own) or 'none'}",
            param_hint="UNIVERSE",
        )
    from astra.cli.text.view import show

    show(analysis, own[universe])
