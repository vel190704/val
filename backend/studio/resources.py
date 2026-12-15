"""J4: what this machine has left (disk, RAM, GPU, CPU), where storage goes, and cleanup of what
can be rebuilt (D-065).

Measured on request, never guessed: RAM from /proc/meminfo, GPU from `nvidia-smi` (3 s timeout),
disk from the storage folder's file system. Anything that can't be measured here (no nvidia-smi,
not Linux) is reported as unknown, not as zero.

Cleanup only offers what the app rebuilds by itself when it needs it again:
- `work`: CFR extracts and scratch under `projects/*/work` (the next render / caption run
  re-extracts its window);
- `cache`: the Remotion bundle cache (`cache/remotion`, rebuilt on the next render);
- `cli`: headless `studio render` scratch (`storage/cli`);
- `orphans`: project folders whose project no longer exists in the database.
Never touched: copied sources, proxies, renders, exports, library items, models, and anything
outside the storage folder (referenced originals). Projects with a queued or running job are
skipped. Deleting needs the plan's token, so what is deleted is exactly what was shown.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from sqlmodel import Session, col, select

from studio.config import get_settings
from studio.db.models import Job, JobStatus, Project

CATEGORIES = {
    "work": "clip extracts and scratch (rebuilt by the next render or caption run)",
    "cache": "renderer bundle cache (rebuilt by the next render)",
    "cli": "headless `studio render` scratch",
    "orphans": "folders of projects that no longer exist",
}


# ---------------------------------------------------------------- measuring


def _meminfo(text: str) -> dict:
    vals = {}
    for line in text.splitlines():
        k, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            vals[k.strip()] = int(parts[0]) * 1024
    return vals


def ram() -> dict:
    try:
        m = _meminfo(Path("/proc/meminfo").read_text())
    except OSError:
        return {"known": False, "note": "RAM is only measured on Linux"}
    total, avail = m.get("MemTotal"), m.get("MemAvailable")
    return {"known": bool(total), "total_bytes": total, "available_bytes": avail,
            "swap_free_bytes": m.get("SwapFree")}


def parse_nvidia_smi(out: str) -> list[dict]:
    gpus = []
    for line in out.strip().splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) < 5:
            continue
        try:
            gpus.append({"name": p[0], "memory_used_mb": int(float(p[1])),
                         "memory_total_mb": int(float(p[2])), "utilization_pct": int(float(p[3])),
                         "temperature_c": int(float(p[4])) if p[4] not in ("", "[N/A]") else None})
        except ValueError:
            continue
    return gpus


def gpu() -> dict:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return {"known": False, "note": "nvidia-smi not found (no NVIDIA GPU or driver here)"}
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
            check=True).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return {"known": False, "note": f"nvidia-smi failed: {str(e)[:120]}"}
    return {"known": True, "gpus": parse_nvidia_smi(out)}


def cpu() -> dict:
    try:
        load = os.getloadavg()
    except (AttributeError, OSError):
        load = None
    return {"cores": os.cpu_count(), "load_1m": round(load[0], 2) if load else None,
            "load_5m": round(load[1], 2) if load else None}


def disk() -> dict:
    st = get_settings()
    out = {}
    for name, p in (("storage", st.storage_dir), ("exports", st.export_path)):
        probe = p
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        try:
            u = shutil.disk_usage(probe)
        except OSError:
            continue
        out[name] = {"path": str(p), "total_bytes": u.total, "free_bytes": u.free,
                     "min_free_bytes": st.min_free_bytes,
                     "low": u.free < st.min_free_bytes * 1.5}
    return out


def snapshot() -> dict:
    return {"cpu": cpu(), "ram": ram(), "gpu": gpu(), "disk": disk()}


# ---------------------------------------------------------------- storage usage


def du(p: Path) -> tuple[int, int]:
    """(bytes, files) under p; symlinks not followed."""
    total = n = 0
    stack = [p]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                            n += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, n


def usage(s: Session) -> dict:
    """Bytes per kind of thing the studio keeps (only what's inside its own folders)."""
    st = get_settings()
    root = st.storage_dir
    kinds: dict[str, int] = {}
    proj_root = root / "projects"
    per_project = []
    names = {p.id: p.title for p in s.exec(select(Project)).all()}
    if proj_root.is_dir():
        for d in proj_root.iterdir():
            if not d.is_dir():
                continue
            row = {"project_id": d.name, "title": names.get(d.name), "bytes": 0}
            for sub in d.iterdir() if d.is_dir() else []:
                b, _ = du(sub) if sub.is_dir() else (sub.stat().st_size, 1)
                kinds[sub.name] = kinds.get(sub.name, 0) + b
                row["bytes"] += b
            per_project.append(row)
    for name in ("library", "cache", "cli", "secrets"):
        if (root / name).exists():
            kinds[name] = du(root / name)[0]
    kinds["models"] = du(st.models_path)[0] if st.models_path.exists() else 0
    kinds["exports"] = du(st.export_path)[0] if st.export_path.exists() else 0
    db = Path(st.db_url.removeprefix("sqlite:///")) if st.db_url.startswith("sqlite") else None
    if db and db.exists():
        kinds["database"] = sum(f.stat().st_size for f in db.parent.glob(db.name + "*"))
    per_project.sort(key=lambda r: -r["bytes"])
    return {"by_kind": kinds, "projects": per_project[:30]}


# ---------------------------------------------------------------- cleanup


def _busy_projects(s: Session) -> set[str]:
    rows = s.exec(select(Job.project_id).where(
        col(Job.status).in_([JobStatus.queued, JobStatus.running]))).all()
    return {p for p in rows if p}


def plan(s: Session, category: str) -> dict:
    if category not in CATEGORIES:
        raise ValueError(f"unknown category {category!r}")
    root = get_settings().storage_dir.resolve()
    busy = _busy_projects(s)
    targets: list[Path] = []
    skipped: list[str] = []
    projects = {p.id for p in s.exec(select(Project)).all()}
    proj_root = root / "projects"
    if category in ("work", "orphans") and proj_root.is_dir():
        for d in sorted(proj_root.iterdir()):
            if not d.is_dir():
                continue
            if category == "orphans":
                if d.name not in projects:
                    targets.append(d)
            elif d.name in busy:
                skipped.append(f"{d.name}: a job is queued or running")
            elif (d / "work").is_dir() and any((d / "work").iterdir()):
                targets.append(d / "work")
    elif category == "cache" and (root / "cache" / "remotion").is_dir():
        if busy:
            skipped.append("a job is queued or running: the renderer may be using the cache")
        else:
            targets.append(root / "cache" / "remotion")
    elif category == "cli" and (root / "cli").is_dir():
        targets.append(root / "cli")
    items = []
    for t in targets:
        b, n = du(t)
        items.append({"path": str(t.relative_to(root)), "bytes": b, "files": n})
    token = hashlib.sha1("|".join(f"{i['path']}:{i['bytes']}" for i in items)
                         .encode()).hexdigest()[:16]
    return {"category": category, "what": CATEGORIES[category], "items": items,
            "bytes": sum(i["bytes"] for i in items), "skipped": skipped, "token": token}


def apply(s: Session, category: str, token: str) -> dict:
    """Delete what `plan` listed, only if nothing changed since (same token)."""
    p = plan(s, category)
    if p["token"] != token:
        raise ValueError("what would be deleted changed since you looked: check again")
    root = get_settings().storage_dir.resolve()
    freed = 0
    for it in p["items"]:
        t = (root / it["path"]).resolve()
        if not t.is_relative_to(root) or t == root:  # never outside storage
            continue
        if t.name == "work":  # keep the folder itself, empty it
            for c in t.iterdir():
                shutil.rmtree(c) if c.is_dir() and not c.is_symlink() else c.unlink()
        else:
            shutil.rmtree(t)
        freed += it["bytes"]
    return {"category": category, "freed_bytes": freed, "items": len(p["items"])}
