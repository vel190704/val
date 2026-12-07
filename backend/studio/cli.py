"""`studio` command-line entrypoint.

Subcommands are added step by step: probe, ingest, extract, worker, render, transcribe, tts.
"""

import logging
from pathlib import Path

import typer

app = typer.Typer(no_args_is_help=True, add_completion=False, help="VALORANT Shorts Studio CLI")


@app.callback()
def _main() -> None:
    """VALORANT Shorts Studio CLI."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@app.command()
def probe(
    file: Path = typer.Argument(..., exists=True, dir_okay=False, help="media file"),
    no_vfr_scan: bool = typer.Option(False, help="skip packet-timestamp VFR scan"),
) -> None:
    """Print stream/fps/duration metadata as JSON."""
    from studio.media.probe import probe as _probe

    typer.echo(_probe(file, scan_vfr=not no_vfr_scan).model_dump_json(indent=2))


@app.command()
def version() -> None:
    """Print the studio version."""
    from importlib.metadata import version as _v

    typer.echo(_v("studio"))


if __name__ == "__main__":
    app()
