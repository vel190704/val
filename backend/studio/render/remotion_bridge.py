"""Run the Remotion renderer (packages/composition/scripts/render.mjs) as a subprocess."""

from __future__ import annotations

import json
import logging
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from studio.config import get_settings
from studio.media.ffmpeg import _detach_kwargs

log = logging.getLogger("studio.remotion")


class RemotionError(RuntimeError):
    pass


def node_bin() -> str:
    from studio.config import get_settings

    exe = get_settings().node_bin or shutil.which("node")
    if not exe:
        raise RemotionError("node not found on PATH (Node 20+ is required for rendering)")
    return exe


def run_remotion(
    props: dict, out: Path, assets_dir: Path, *, crf: int = 18, still_frame: int | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> None:
    s = get_settings()
    comp_dir = s.composition_dir
    script = comp_dir / "scripts" / "render.mjs"
    if not script.exists():
        raise RemotionError(f"renderer not found: {script}")
    if not (comp_dir / "node_modules").exists():
        raise RemotionError(f"{comp_dir}/node_modules missing — run `pnpm install`")
    cache = s.storage_dir / "cache" / "remotion"
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                     dir=assets_dir) as pf:
        json.dump(props, pf)
        props_path = pf.name
    argv = [node_bin(), str(script), "--props", props_path, "--out", str(out),
            "--assets", str(assets_dir), "--bundle-cache", str(cache), "--crf", str(crf)]
    if s.render_concurrency:
        argv += ["--concurrency", str(s.render_concurrency)]
    if still_frame is not None:
        argv += ["--still", str(still_frame)]
    log.info("$ %s", shlex.join(argv))
    error: str | None = None
    with tempfile.TemporaryFile("w+") as err:
        proc = subprocess.Popen(argv, cwd=comp_dir, stdout=subprocess.PIPE, stderr=err,
                                text=True, **_detach_kwargs())
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    log.debug("remotion: %s", line.rstrip())
                    continue
                if msg.get("type") == "progress" and on_progress:
                    on_progress(float(msg.get("progress", 0)))
                elif msg.get("type") == "error":
                    error = msg.get("message")
                elif msg.get("type") == "stage":
                    log.info("remotion stage: %s", msg)
            rc = proc.wait()
        except BaseException:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise
        finally:
            Path(props_path).unlink(missing_ok=True)
        if rc != 0:
            err.seek(0)
            tail = "\n".join(err.read().strip().splitlines()[-30:])
            raise RemotionError(f"remotion render failed (exit {rc}): {error or ''}\n{tail}")
