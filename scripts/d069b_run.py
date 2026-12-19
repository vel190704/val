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

Recordings are imported by reference (read in place, never written). Prints JSON only; no
secrets, no paths other than the storage-relative ones.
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

    pid = c.post("/api/projects", json={"title": "d069b"}).json()["id"]
    m1 = c.post(f"/api/projects/{pid}/media/local", json={"path": str(main)}).json()
    m2 = (c.post(f"/api/projects/{pid}/media/local", json={"path": str(mate)}).json()
          if mate else None)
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
    a = ap.parse_args()
    import logging

    # timestamped INFO log on stderr: every ffmpeg / renderer command and the renderer's stages
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s.%(msecs)03d %(name)s %(message)s", datefmt="%H:%M:%S")

    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.config import REPO_ROOT, get_settings
    from studio.worker.runner import run_once

    st = get_settings()
    real = (REPO_ROOT / "storage").resolve()
    if st.storage_dir.resolve() == real or "STUDIO_STORAGE_DIR" not in os.environ:
        sys.exit("refusing: set STUDIO_STORAGE_DIR to a throwaway folder (not the real storage)")
    c = TestClient(create_app())

    def run_all() -> None:
        while run_once("d069b") is not None:
            pass

    pid, work = setup(c, a.main.resolve(), a.mate.resolve() if a.mate else None, run_all)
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

        def worker() -> subprocess.Popen:
            # own session = own process group, so a "Ctrl-C" reaches exactly this worker tree
            return subprocess.Popen([str(studio), "worker"], start_new_session=True,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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

        # 1) Ctrl-C during the render → queued → restart → succeeded
        rid = c.post(f"/api/projects/{pid}/renders", json={}).json()["id"]
        job = c.get(f"/api/renders/{rid}").json()["job_id"]
        w = worker()
        at = wait_stage(c, job, a.kill_stage)
        left = stop(w, signal.SIGINT)
        after_int = {"job": c.get(f"/api/jobs/{job}").json()["status"],
                     "render": render_status(rid)}
        w = worker()
        fin = until(job, ("succeeded", "failed", "cancelled"))
        stop(w, signal.SIGINT)
        out["ctrl_c"] = {"stopped_at_stage": at, "processes_left": left, "after_stop": after_int,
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
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
