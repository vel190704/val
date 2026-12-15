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
def add(
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    project: str | None = typer.Option(None, help="existing project id"),
    title: str | None = typer.Option(None, help="create a new project with this title"),
    copy: bool = typer.Option(False, "--copy", help="copy into storage instead of referencing"),
) -> None:
    """Register a file with a project (DB) and queue an ingest job for the worker."""
    from studio import services
    from studio.db.session import session_scope

    with session_scope() as s:
        if project is None:
            project = services.create_project(s, title or file.stem).id
        asset, job = services.add_local_media(s, project, file, "copy" if copy else "reference")
    typer.echo(f"project {project}\nasset   {asset.id}\njob     {job.id} (queued)")


@app.command()
def worker(
    once: bool = typer.Option(False, "--once", help="run at most one job, then exit"),
    until_idle: bool = typer.Option(False, "--until-idle", help="exit when the queue is empty"),
) -> None:
    """Run the job worker (one job at a time)."""
    from studio.worker.runner import run_forever, run_once

    if once:
        ran = run_once()
        raise typer.Exit(0 if ran in (None, True) else 1)
    run_forever(stop_when_idle=until_idle)


@app.command()
def jobs(limit: int = typer.Option(20)) -> None:
    """List recent jobs."""
    from sqlmodel import select

    from studio.db.models import Job
    from studio.db.session import session_scope

    with session_scope() as s:
        rows = s.exec(select(Job).order_by(Job.created_at.desc()).limit(limit)).all()
    for j in rows:
        err = (j.error or "").strip().splitlines()[:1]
        typer.echo(f"{j.id}  {j.type:<8} {j.status:<9} {j.progress:6.1%} {j.stage or '':<14} "
                   f"{err[0][:80] if err else ''}")


@app.command()
def render(
    project_json: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path = typer.Option(..., "-o", "--out", help="output .mp4"),
    work: Path | None = typer.Option(None, help="work dir (default: storage/cli/<hash>)"),
    keep_work: bool = typer.Option(False, help="keep base.mp4 / mix.wav / video.mp4"),
    variant: str | None = typer.Option(None, help="render this hook variant id"),
) -> None:
    """Headless render of a project.json (paths relative to the JSON). Exits 1 if invalid."""
    import hashlib

    from studio.config import get_settings
    from studio.render.pipeline import FileResolver, load_composition, render_composition

    c = load_composition(project_json)
    try:
        c = c.with_variant(variant)
    except ValueError as e:
        typer.echo(f"error: {e}; variants: {[v.id for v in c.variants]}", err=True)
        raise typer.Exit(2) from e
    key = hashlib.sha1(str(project_json.resolve()).encode()).hexdigest()[:10]
    root = get_settings().storage_dir / "cli" / key
    rep = render_composition(c, out.resolve(), FileResolver(project_json.resolve().parent, root),
                             (work or root / "render").resolve(),
                             on_progress=_print_progress, keep_work=keep_work)
    for chk in rep.validation.checks:
        typer.echo(f"  {'ok ' if chk.ok else 'BAD'} {chk.name:<12} {chk.actual or ''}")
    typer.echo(f"{'VALID' if rep.ok else 'INVALID'}: {rep.output}  (report: "
               f"{Path(rep.output).with_suffix('.report.json')})")
    raise typer.Exit(0 if rep.ok else 1)


@app.command()
def watch(
    folder: list[Path] = typer.Option([], "--folder", help="add a folder to watch (repeatable)"),
    enable: bool | None = typer.Option(None, "--enable/--disable", help="turn watching on/off"),
    scan: bool = typer.Option(True, "--scan/--no-scan", help="scan once now"),
) -> None:
    """J1: configure watched folders and/or scan them once (the worker scans while idle)."""
    from studio import watch as w
    from studio.db.session import session_scope

    with session_scope() as s:
        cfg = w.get_config(s)
        if folder or enable is not None:
            body = {**cfg, "folders": cfg["folders"] + [{"path": str(f)} for f in folder]}
            if enable is not None:
                body["enabled"] = enable
            try:
                cfg = w.set_config(s, body)
            except w.WatchError as e:
                typer.echo(f"error: {e}", err=True)
                raise typer.Exit(2) from e
        typer.echo(f"watching {'ON' if cfg['enabled'] else 'off'}: "
                   + (", ".join(f["path"] for f in cfg["folders"]) or "no folders"))
        if scan and cfg["folders"]:
            res = w.scan(s, auto_import=cfg["enabled"])
            typer.echo(f"seen {res['seen']}, new {res['new']}, settling {res['settling']}, "
                       f"duplicates {res['duplicates']}, imported {len(res['imported'])}")
            for x in res["imported"]:
                typer.echo(f"  + {x['path']} -> project {x['project_id']}")


@app.command()
def version() -> None:
    """Print the studio version."""
    from importlib.metadata import version as _v

    typer.echo(_v("studio"))


if __name__ == "__main__":
    app()
