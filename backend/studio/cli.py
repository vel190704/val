"""`studio` command-line entrypoint.

Subcommands are added step by step: probe, ingest, extract, worker, render, transcribe, tts.
"""

import typer

app = typer.Typer(no_args_is_help=True, add_completion=False, help="VALORANT Shorts Studio CLI")


@app.callback()
def _main() -> None:
    """VALORANT Shorts Studio CLI."""


@app.command()
def version() -> None:
    """Print the studio version."""
    from importlib.metadata import version as _v

    typer.echo(_v("studio"))


if __name__ == "__main__":
    app()
