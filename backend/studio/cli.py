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
def ingest(
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    project: str = typer.Option("cli", help="project id (folder under storage/projects)"),
    copy: bool = typer.Option(False, "--copy", help="copy the original into storage"),
) -> None:
    """Reference the original in place (default) or --copy it; build proxy + contact sheet."""
    from studio.media.ingest import ingest_file

    mode = "copy" if copy else "reference"
    res = ingest_file(file, project, mode=mode, on_progress=_print_progress)
    typer.echo(res.model_dump_json(indent=2))


@app.command()
def extract(
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    in_ms: int = typer.Option(..., "--in-ms"),
    out_ms: int = typer.Option(..., "--out-ms"),
    project: str = typer.Option("cli"),
    asset: str = typer.Option("adhoc", help="asset id used in the output filename"),
) -> None:
    """CFR re-encode of [in-2s, out+2s] with all audio streams. Prints JSON."""
    from studio.media.ingest import extract_range

    res = extract_range(file, project, asset, in_ms, out_ms, on_progress=_print_progress)
    typer.echo(res.model_dump_json(indent=2))


def _print_progress(frac: float, stage: str) -> None:
    typer.echo(f"\r{stage:>14} {frac:6.1%}", err=True, nl=frac >= 1.0)


@app.command()
def version() -> None:
    """Print the studio version."""
    from importlib.metadata import version as _v

    typer.echo(_v("studio"))


if __name__ == "__main__":
    app()
