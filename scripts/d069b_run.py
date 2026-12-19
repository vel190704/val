"""D-069B hardware checks on real recordings, on a throwaway storage (see the D-069B checklist).

Run from the repo root, with a storage folder that is *not* the real one:

    export STUDIO_STORAGE_DIR=/tmp/d069b STUDIO_SOURCE_ROOTS=<folder with the recordings>
    uv --directory backend run python ../scripts/d069b_run.py render MAIN [MATE]
    uv --directory backend run python ../scripts/d069b_run.py cancel MAIN [MATE] --stage base
    uv --directory backend run python ../scripts/d069b_run.py recover MAIN [MATE]

`render`  one render (single POV with MAIN only, dual POV with MATE), prints the report summary.
`cancel`  cancels the render once the job reports --stage (extract | base | overlay | ...).
`sync`    test B (two POVs of one round): audio + replay-clock sync suggestions, HUD evidence on
          both, incidents on the audio offset (each banner one fact seen by both POVs?), then a
          dual-POV render on that offset with its checks.
`recover` runs a real `studio worker` subprocess: Ctrl-C (SIGINT to its process group) during
          the render → queued → restart → succeeded; then SIGKILL during the render → restart →
          failed / interrupted → retry → succeeded. Only processes this script started are
          signalled.

Recordings are imported by reference (read in place, never written).

Isolation (checked before anything that can open a database): STUDIO_STORAGE_DIR must be set in
the environment and name a folder that is new or empty, outside the repo's `storage/` and outside
the storage / database the app would use without it (`.env` included). The database the app will
open (`STUDIO_DATABASE_URL`, `.env` included, or `<storage>/studio.db`) must be a SQLite file
inside that folder; anything else (another scheme, in-memory, `file:` URIs, query options, a path
that can't be resolved) is refused. Relative paths are taken from the current directory, as the
app does; symlinks are followed.

Output is for your own machine. stdout (JSON) can contain absolute local paths, in-game names
read off the screen (incident titles), and this machine's hostname (in worker error messages);
the stderr log has every ffmpeg / renderer command with full paths. Review and redact both
before pasting them anywhere public.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path


def nvidia_used_mb() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             timeout=10).stdout
        return int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


class Peak(threading.Thread):
    """Whole-GPU VRAM and whole-system RAM in use, sampled every 0.5 s."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.vram = self.ram_kb = 0
        self.stop = False

    def run(self) -> None:
        while not self.stop:
            self.vram = max(self.vram, nvidia_used_mb() or 0)
            mi = dict(line.split(":", 1) for line in open("/proc/meminfo"))
            used = int(mi["MemTotal"].split()[0]) - int(mi["MemAvailable"].split()[0])
            self.ram_kb = max(self.ram_kb, used)
            time.sleep(0.5)


def descendants(pid: int) -> list[int]:
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        kids = subprocess.run(["pgrep", "-P", str(p)], capture_output=True, text=True).stdout
        for k in kids.split():
            out.append(int(k))
            todo.append(int(k))
    return out


def alive(pids: list[int]) -> list[int]:
    res = []
    for p in pids:
        try:
            os.kill(p, 0)
            res.append(p)
        except OSError:
            pass
    return res


class Refused(SystemExit):
    """The run would not be isolated (or can't be checked): exit before touching any database."""

    def __init__(self, why: str) -> None:
        super().__init__(f"refusing: {why}")


def _abs(p: str | Path, cwd: Path) -> Path:
    q = Path(p).expanduser()
    return (q if q.is_absolute() else cwd / q).resolve()


def _inside(p: Path, root: Path) -> bool:
    return p == root or p.is_relative_to(root)


def sqlite_file(url: str, storage: Path, cwd: Path) -> Path:
    """The file a SQLAlchemy URL opens, exactly as `studio.db.session.get_engine` reads it
    (empty = the app's default `<storage>/studio.db`). Fails closed on anything else."""
    if not url:
        return storage / "studio.db"
    try:
        from sqlalchemy.engine import make_url

        u = make_url(url)
    except Exception as e:  # noqa: BLE001 — unparseable = unsafe
        raise Refused(f"can't parse the database URL ({type(e).__name__})") from None
    if u.drivername not in ("sqlite", "sqlite+pysqlite"):
        raise Refused(f"database scheme {u.drivername!r}: only a SQLite file can be checked")
    db = u.database or ""
    if not db or db == ":memory:" or db.startswith("file:") or u.query:
        raise Refused("in-memory / URI / query-option SQLite URLs can't be checked; "
                      "use a plain file path or leave STUDIO_DATABASE_URL empty")
    return _abs(db, cwd)


def check_isolation(storage_dir: str | Path, database_url: str, *, protected: list[Path],
                    protected_db: list[Path], cwd: Path) -> tuple[Path, Path]:
    """(storage, database file) for a safe throwaway run, or Refused. Pure: reads only the
    folder listing of the scratch storage."""
    storage = _abs(storage_dir, cwd)
    prot = [_abs(x, cwd) for x in protected]
    for r in prot:
        if _inside(storage, r) or _inside(r, storage):
            raise Refused(f"the storage folder is, is inside, or contains a real storage ({r})")
    if storage.exists():
        if not storage.is_dir():
            raise Refused(f"{storage} exists and is not a folder")
        if any(storage.iterdir()):
            raise Refused(f"{storage} already has data; use a new or empty folder")
    db = sqlite_file(database_url, storage, cwd)
    if not _inside(db, storage):
        raise Refused(f"the database would be {db}, outside the scratch storage {storage} "
                      "(set STUDIO_DATABASE_URL= empty to use <storage>/studio.db)")
    for r in prot:
        if _inside(db, r):
            raise Refused(f"the database would be inside a real storage ({r})")
    for d in protected_db:
        if db == _abs(d, cwd):
            raise Refused("the database would be the app's normal database")
    return storage, db


def isolation_from_settings(cwd: Path | None = None) -> tuple[Path, Path]:
    """Resolve storage + database exactly as the app will (process env, then `.env`), and what
    they'd be without this run's overrides (the real ones), then check. Imports only
    `studio.config`, which opens nothing."""
    from studio.config import REPO_ROOT, Settings

    cwd = cwd or Path.cwd()
    if not os.environ.get("STUDIO_STORAGE_DIR"):
        raise Refused("set STUDIO_STORAGE_DIR to a new, empty throwaway folder")
    try:
        now = Settings()
        saved = {k: os.environ.pop(k) for k in ("STUDIO_STORAGE_DIR", "STUDIO_DATABASE_URL")
                 if k in os.environ}
        try:
            normal = Settings()
        finally:
            os.environ.update(saved)
    except Exception as e:  # noqa: BLE001 — settings we can't read = can't check
        raise Refused(f"can't read the app's settings ({type(e).__name__})") from None
    protected = [REPO_ROOT / "storage", normal.storage_dir]
    protected_db = []
    try:
        protected_db.append(sqlite_file(normal.database_url, _abs(normal.storage_dir, cwd), cwd))
    except Refused:
        pass  # the normal database isn't a SQLite file: it can't be ours anyway
    return check_isolation(now.storage_dir, now.database_url, protected=protected,
                           protected_db=protected_db, cwd=cwd)


def check_recordings(paths: list[Path | None], cwd: Path | None = None) -> list[Path | None]:
    """Each given recording exists and is a file (absolute paths back), else a clear error."""
    cwd = cwd or Path.cwd()
    out: list[Path | None] = []
    for p in paths:
        if p is None:
            out.append(None)
            continue
        q = _abs(p, cwd)
        if not q.is_file():
            raise SystemExit(f"recording not found: {q} (pass an absolute path; the uv "
                             "command runs from backend/, so relative paths resolve there)")
        out.append(q)
    return out


def cleanup_workers(procs: list[subprocess.Popen], grace_s: float = 10.0) -> list[str]:
    """Stop the workers this script started (and the child processes they started, which run in
    their own sessions), nothing else. Returns problems instead of raising."""
    problems: list[str] = []
    for w in procs:
        kids = descendants(w.pid) if w.poll() is None else []
        if w.poll() is None:
            try:
                os.killpg(w.pid, signal.SIGTERM)
                w.wait(grace_s)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(w.pid, signal.SIGKILL)
                    w.wait(grace_s)
                except (OSError, subprocess.TimeoutExpired) as e:
                    problems.append(f"worker {w.pid} still running: {type(e).__name__}")
            except OSError as e:
                problems.append(f"worker {w.pid}: {type(e).__name__}: {e}")
        for k in alive(kids):
            try:
                os.kill(k, signal.SIGKILL)
            except OSError as e:
                problems.append(f"child {k}: {type(e).__name__}")
    return problems


def checks_of(rep: dict) -> dict:
    """Every check with ok / warning / actual; `raised` = warnings that actually fired."""
    cs = (rep.get("validation") or {}).get("checks", [])
    return {
        "failed": [c["name"] for c in cs if not c["ok"] and not c.get("warning")],
        "warnings_raised": {c["name"]: c.get("actual") for c in cs
                            if c.get("warning") and not c["ok"]},
        "warning_checks": {c["name"]: {"ok": c["ok"], "actual": c.get("actual")}
                           for c in cs if c.get("warning")},
    }


def setup(c, main: Path, mate: Path | None, run_all) -> tuple[str, Path]:  # noqa: ANN001
    from studio.config import get_settings

    def ok(r, what: str) -> dict:  # noqa: ANN001
        if r.status_code >= 400:
            raise SystemExit(f"{what} failed ({r.status_code}): {r.json().get('detail', r.text)}")
        return r.json()

    pid = ok(c.post("/api/projects", json={"title": "d069b"}), "creating the project")["id"]
    m1 = ok(c.post(f"/api/projects/{pid}/media/local", json={"path": str(main)}),
            f"importing {main.name}")
    m2 = (ok(c.post(f"/api/projects/{pid}/media/local", json={"path": str(mate)}),
             f"importing {mate.name}") if mate else None)
    run_all()
    dur = c.get(f"/api/media/{m1['id']}").json()["duration_ms"]
    comp = c.post(f"/api/projects/{pid}/composition/init",
                  json={"media_id": m1["id"], "in_ms": 500,
                        "out_ms": min(dur - 500, 14000)}).json()
    if m2:
        comp["sources"].append({"id": "mate", "media_id": m2["id"], "role": "teammate_pov",
                                "sync_offset_ms": 0, "audio_tracks": []})
        lay = dict(comp["layout"])
        lay["type"] = "dual_pov"
        lay["dual"] = {**lay["dual"], "second_source_id": "mate"}
        comp["layout"] = lay
    r = c.put(f"/api/projects/{pid}/composition", json=comp)
    assert r.status_code == 200, r.text
    return pid, get_settings().storage_dir / "projects" / pid / "work"


def wait_stage(c, job_id: str, stage: str, timeout: float = 300) -> str | None:  # noqa: ANN001
    t0, seen = time.time(), None
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{job_id}").json()
        seen = j.get("stage")
        if j["status"] == "running" and seen and stage in seen.lower():
            return seen
        if j["status"] in ("succeeded", "failed", "cancelled"):
            return None
        time.sleep(0.2)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["render", "cancel", "recover", "sync"])
    ap.add_argument("main", type=Path)
    ap.add_argument("mate", type=Path, nargs="?")
    ap.add_argument("--stage", default="base")
    ap.add_argument("--kill-stage", default="overlay",
                    help="recover: stage at which the worker is stopped / killed")
    ap.add_argument("--abort-after-worker", action="store_true",
                    help="recover, for tests: fail right after the first worker starts (checks "
                         "that a failed run leaves no worker behind)")
    a = ap.parse_args()
    import logging

    # timestamped INFO log on stderr: every ffmpeg / renderer command and the renderer's stages
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s.%(msecs)03d %(name)s %(message)s", datefmt="%H:%M:%S")

    # nothing that can open a database is imported before these two checks
    storage, db = isolation_from_settings()
    a.main, a.mate = check_recordings([a.main, a.mate])
    log = logging.getLogger("d069b")
    log.info("isolated run: storage %s, database %s", storage, db)

    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.config import get_settings
    from studio.worker.runner import run_once

    get_settings.cache_clear()
    st = get_settings()
    if _abs(st.storage_dir, Path.cwd()) != storage or \
            sqlite_file(st.database_url, storage, Path.cwd()) != db:
        raise Refused("the settings changed between the check and the run")
    c = TestClient(create_app())

    def run_all() -> None:
        while run_once("d069b") is not None:
            pass

    pid, work = setup(c, a.main, a.mate, run_all)
    renders = work.parent / "renders"
    out: dict = {"layout": "dual_pov" if a.mate else "single_pov"}

    if a.mode == "render":
        peak = Peak()
        peak.start()
        rid = c.post(f"/api/projects/{pid}/renders", json={}).json()["id"]
        t = time.time()
        run_all()
        out["render_wall_s"] = round(time.time() - t, 1)
        peak.stop = True
        d = c.get(f"/api/renders/{rid}").json()
        rep = d["report"] or {}
        out.update(status=d["status"], encoder=rep.get("encoder"),
                   encoder_fallback=rep.get("encoder_fallback"), timings_s=rep.get("timings_s"),
                   peak_vram_mb=peak.vram, peak_ram_in_use_gb=round(peak.ram_kb / 1024**2, 2),
                   **checks_of(rep),
                   output=str((renders / f"{rid}.mp4").relative_to(st.storage_dir)),
                   work_left=sorted(str(p.relative_to(work)) for p in work.rglob("*"))
                   if work.exists() else [])
    elif a.mode == "cancel":
        rid = c.post(f"/api/projects/{pid}/renders", json={}).json()["id"]
        job_id = c.get(f"/api/renders/{rid}").json()["job_id"]
        th = threading.Thread(target=run_all)
        th.start()
        seen = wait_stage(c, job_id, a.stage)
        tc = time.time()
        c.post(f"/api/jobs/{job_id}/cancel")
        th.join(120)
        out["stopped_after_s"] = round(time.time() - tc, 1)
        time.sleep(1.0)
        out.update(cancelled_at_stage=seen,
                   job=c.get(f"/api/jobs/{job_id}").json()["status"],
                   render=c.get(f"/api/renders/{rid}").json()["status"],
                   children_left=alive(descendants(os.getpid())),
                   work_render_dirs=sorted(p.name for p in work.glob("render-*"))
                   if work.exists() else [],
                   part_files=sorted(p.name for p in renders.rglob("*.part*"))
                   if renders.exists() else [],
                   vram_mb_after=nvidia_used_mb())
    elif a.mode == "sync":
        assert a.mate, "sync needs two recordings"
        comp = c.get(f"/api/projects/{pid}/composition").json()
        sug = {}
        for method in ("audio", "replay_clock"):
            j = c.post(f"/api/projects/{pid}/sync-suggest",
                       json={"source_id": "mate", "method": method}).json()
            run_all()
            jj = c.get(f"/api/jobs/{j['id']}").json()
            sug[method] = {"status": jj["status"], "result": jj.get("result"),
                           "error": (jj.get("error") or "")[:200]}
        out["sync"] = sug
        for src in comp["sources"]:
            j = c.post(f"/api/media/{src['media_id']}/analyse", json={}).json()
            run_all()
            jj = c.get(f"/api/jobs/{j['id']}").json()
            obs = c.get(f"/api/media/{src['media_id']}/observations").json() \
                if jj["status"] == "succeeded" else []
            obs = obs.get("observations", obs) if isinstance(obs, dict) else obs
            out.setdefault("hud", {})[src["id"]] = {
                "job": jj["status"],
                "banners": [(o["t_ms"], o["kind"], o["value"]) for o in obs
                            if o["kind"] in ("round_end", "phase", "spike")]}
        res = (sug["audio"].get("result") or {})
        off = res.get("offset_ms")
        if off is not None:
            comp = c.get(f"/api/projects/{pid}/composition").json()
            comp["sources"][1]["sync_offset_ms"] = off
            assert c.put(f"/api/projects/{pid}/composition", json=comp).status_code == 200
            inc = c.post(f"/api/projects/{pid}/incidents/build").json()
            out["incidents"] = [
                {"title": i["title"], "facts": [(f["kind"], f.get("main_ms"), f.get("povs"))
                                                for f in i["facts"]],
                 "contradictions": i["contradictions"]} for i in inc["incidents"]]
            rid = c.post(f"/api/projects/{pid}/renders", json={}).json()["id"]
            run_all()
            d = c.get(f"/api/renders/{rid}").json()
            out["render"] = {"status": d["status"], "offset_ms": off,
                             **checks_of(d["report"] or {}),
                             "output": str((renders / f"{rid}.mp4").relative_to(st.storage_dir))}
    else:
        studio = Path(sys.executable).parent / "studio"
        started: list[subprocess.Popen] = []

        def worker() -> subprocess.Popen:
            # own session = own process group, so a "Ctrl-C" reaches exactly this worker
            p = subprocess.Popen([str(studio), "worker"], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            started.append(p)
            logging.getLogger("d069b").info("started worker pid %d", p.pid)
            return p

        def until(job_id: str, states: tuple, timeout: float = 300) -> str:
            t0 = time.time()
            while time.time() - t0 < timeout:
                s = c.get(f"/api/jobs/{job_id}").json()["status"]
                if s in states:
                    return s
                time.sleep(0.3)
            return "timeout"

        def stop(w: subprocess.Popen, sig: int) -> list[int]:
            kids = descendants(w.pid)
            if sig == signal.SIGINT:
                os.killpg(w.pid, signal.SIGINT)  # what Ctrl-C in its terminal does
            else:
                w.kill()  # the worker only, like "End task" / kill -9
            w.wait(60)
            time.sleep(2.0)
            return alive(kids)

        def render_status(rid: str) -> dict:
            d = c.get(f"/api/renders/{rid}").json()
            return {"status": d["status"],
                    "stage": (d["report"] or {}).get("stage"),
                    "error": ((d["report"] or {}).get("error") or "")[:120]}

        try:
            # 1) Ctrl-C during the render → queued → restart → succeeded
            rid = c.post(f"/api/projects/{pid}/renders", json={}).json()["id"]
            job = c.get(f"/api/renders/{rid}").json()["job_id"]
            w = worker()
            if a.abort_after_worker:
                raise RuntimeError("aborted on request (--abort-after-worker)")
            at = wait_stage(c, job, a.kill_stage)
            left = stop(w, signal.SIGINT)
            after_int = {"job": c.get(f"/api/jobs/{job}").json()["status"],
                         "render": render_status(rid)}
            w = worker()
            fin = until(job, ("succeeded", "failed", "cancelled"))
            stop(w, signal.SIGINT)
            out["ctrl_c"] = {"stopped_at_stage": at, "processes_left": left,
                             "after_stop": after_int,
                             "after_restart": {"job": fin, "render": render_status(rid)}}
            # 2) SIGKILL during the render → restart → failed / interrupted → retry → succeeded
            rid = c.post(f"/api/projects/{pid}/renders", json={}).json()["id"]
            job = c.get(f"/api/renders/{rid}").json()["job_id"]
            w = worker()
            at = wait_stage(c, job, a.kill_stage)
            left = stop(w, signal.SIGKILL)
            comm = Path("/proc/{}/comm")
            orphans = [comm.as_posix().format(p) for p in left]
            orphans = [Path(f).read_text().strip() if Path(f).exists() else f for f in orphans]
            for p in left:  # ours: children of the worker we killed
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass
            w = worker()
            time.sleep(3.0)  # recover_orphans runs at start-up
            after_restart = {"job": c.get(f"/api/jobs/{job}").json()["status"],
                             "render": render_status(rid)}
            r = c.post(f"/api/jobs/{job}/retry")
            fin = until(job, ("succeeded", "failed", "cancelled"))
            stop(w, signal.SIGINT)
            out["kill"] = {"killed_at_stage": at, "orphaned_children": len(orphans),
                           "orphans": orphans,
                           "after_restart": after_restart, "retry_http": r.status_code,
                           "after_retry": {"job": fin, "render": render_status(rid)}}
        finally:
            # whatever happened: stop only the workers started here; keep the primary error
            problems = cleanup_workers(started)
            if problems:
                print("cleanup problems: " + "; ".join(problems), file=sys.stderr)
                out["cleanup_problems"] = problems
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
