"""scripts/d069b_run.py safety: isolation before any database, clear errors, worker cleanup.

Only temporary folders and scratch databases; the "real" storage here is a temp folder too.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "d069b_run.py"
BACKEND = REPO / "backend"


@pytest.fixture(scope="module")
def d():
    spec = importlib.util.spec_from_file_location("d069b_run", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def real(tmp_path):
    r = tmp_path / "real-storage"
    r.mkdir()
    (r / "studio.db").write_bytes(b"not touched")
    return r


def _check(d, storage, url="", *, real, cwd, protected_db=()):
    return d.check_isolation(storage, url, protected=[real], protected_db=list(protected_db),
                             cwd=cwd)


# ---------------------------------------------------------------- isolation (pure)


def test_new_or_empty_scratch_with_default_database(d, tmp_path, real):
    st, db = _check(d, tmp_path / "scratch", real=real, cwd=tmp_path)
    assert st == (tmp_path / "scratch").resolve() and db == st / "studio.db"
    (tmp_path / "empty").mkdir()
    assert _check(d, tmp_path / "empty", real=real, cwd=tmp_path)[0].name == "empty"


@pytest.mark.parametrize("where", ["equal", "inside", "contains", "dotdot"])
def test_real_storage_refused(d, tmp_path, real, where):
    storage = {"equal": real, "inside": real / "sub", "contains": tmp_path,
               "dotdot": real / "x" / ".."}[where]
    with pytest.raises(d.Refused, match="real storage"):
        _check(d, storage, real=real, cwd=tmp_path)
    assert (real / "studio.db").read_bytes() == b"not touched"


def test_existing_data_refused(d, tmp_path, real):
    s = tmp_path / "used"
    s.mkdir()
    (s / "studio.db").write_bytes(b"")
    with pytest.raises(d.Refused, match="already has data"):
        _check(d, s, real=real, cwd=tmp_path)
    f = tmp_path / "afile"
    f.write_text("x")
    with pytest.raises(d.Refused, match="not a folder"):
        _check(d, f, real=real, cwd=tmp_path)


def test_relative_paths_resolve_from_cwd(d, tmp_path, real):
    st, db = _check(d, "scratch", "sqlite:///scratch/x.db", real=real, cwd=tmp_path)
    assert st == (tmp_path / "scratch").resolve() and db == st / "x.db"
    with pytest.raises(d.Refused, match="outside the scratch storage"):
        _check(d, "scratch", "sqlite:///elsewhere.db", real=real, cwd=tmp_path)


def test_database_url_outside_or_real_refused(d, tmp_path, real):
    with pytest.raises(d.Refused, match="outside the scratch storage"):
        _check(d, tmp_path / "s", f"sqlite:///{tmp_path}/other.db", real=real, cwd=tmp_path)
    with pytest.raises(d.Refused, match="outside the scratch storage"):
        _check(d, tmp_path / "s", f"sqlite:///{real}/studio.db", real=real, cwd=tmp_path)
    # absolute four-slash form inside the scratch storage is fine
    st, db = _check(d, tmp_path / "s", f"sqlite:///{tmp_path}/s/a.db", real=real, cwd=tmp_path)
    assert db == st / "a.db"


def test_normal_database_refused(d, tmp_path, real):
    st = tmp_path / "s"
    with pytest.raises(d.Refused, match="normal database"):
        _check(d, st, real=real, cwd=tmp_path, protected_db=[st / "studio.db"])


def test_symlink_out_of_scratch_refused(d, tmp_path, real):
    st = tmp_path / "s"
    st.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(d.Refused, match="real storage"):
        _check(d, link, real=real, cwd=tmp_path)


@pytest.mark.parametrize("url", ["postgresql://u@h/db", "sqlite://", "sqlite:///:memory:",
                                 "sqlite:///file:x.db?mode=ro&uri=true", "sqlite:///a.db?x=1",
                                 "not a url at all ::", "mysql+pymysql://h/d"])
def test_unsupported_urls_fail_closed(d, tmp_path, real, url):
    with pytest.raises(d.Refused):
        _check(d, tmp_path / "s", url, real=real, cwd=tmp_path)


def test_isolation_from_settings_reads_the_apps_settings(d, tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_STORAGE_DIR", str(tmp_path / "scratch"))
    monkeypatch.setenv("STUDIO_DATABASE_URL", "")
    st, db = d.isolation_from_settings(cwd=tmp_path)
    assert db == st / "studio.db"
    monkeypatch.setenv("STUDIO_DATABASE_URL", f"sqlite:///{tmp_path}/out.db")
    with pytest.raises(d.Refused, match="outside"):
        d.isolation_from_settings(cwd=tmp_path)
    monkeypatch.delenv("STUDIO_STORAGE_DIR")
    with pytest.raises(d.Refused, match="STUDIO_STORAGE_DIR"):
        d.isolation_from_settings(cwd=tmp_path)
    assert os.environ.get("STUDIO_DATABASE_URL")  # restored after the "normal" read
    assert not (tmp_path / "out.db").exists() and not (tmp_path / "scratch").exists()


# ---------------------------------------------------------------- recordings


def test_missing_recording_is_a_clear_error(d, tmp_path):
    with pytest.raises(SystemExit, match=r"recording not found: .*nope\.mp4"):
        d.check_recordings([tmp_path / "nope.mp4"])
    with pytest.raises(SystemExit, match="recording not found"):
        d.check_recordings([tmp_path])  # a folder is not a recording
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    assert d.check_recordings([Path("a.mp4"), None], cwd=tmp_path) == [f.resolve(), None]


# ---------------------------------------------------------------- worker cleanup


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    st = Path(f"/proc/{pid}/stat")
    return not (st.exists() and st.read_text().split(")")[-1].split()[0] == "Z")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_cleanup_stops_only_listed_workers_and_their_detached_children(d):
    ours = subprocess.Popen(["sh", "-c", "setsid sleep 61 & wait"], start_new_session=True)
    other = subprocess.Popen(["sleep", "62"], start_new_session=True)
    done = subprocess.Popen(["true"], start_new_session=True)
    done.wait()
    try:
        for _ in range(50):
            kids = d.descendants(ours.pid)
            if kids:
                break
            time.sleep(0.05)
        assert kids, "child not started"
        assert d.cleanup_workers([ours, done], grace_s=5) == []
        assert ours.poll() is not None
        time.sleep(0.2)
        assert not any(_alive(k) for k in kids)  # the child in its own session too
        assert other.poll() is None  # not ours: untouched
    finally:
        other.kill()
        other.wait()


# ---------------------------------------------------------------- the script, end to end


def _run(args, env, timeout=120):
    e = {**os.environ, "ANTHROPIC_API_KEY": "", **env}
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=BACKEND, env=e,
                          capture_output=True, text=True, timeout=timeout)


def test_script_refuses_before_any_database(tmp_path):
    used = tmp_path / "used"
    used.mkdir()
    (used / "keep.txt").write_text("mine")
    r = _run(["render", str(tmp_path / "a.mp4")], {"STUDIO_STORAGE_DIR": str(used),
                                                    "STUDIO_DATABASE_URL": ""})
    assert r.returncode != 0 and "already has data" in r.stderr
    assert sorted(p.name for p in used.iterdir()) == ["keep.txt"]

    out_db = tmp_path / "elsewhere.db"
    r = _run(["render", str(tmp_path / "a.mp4")],
             {"STUDIO_STORAGE_DIR": str(tmp_path / "s"), "STUDIO_DATABASE_URL":
              f"sqlite:///{out_db}"})
    assert r.returncode != 0 and "outside the scratch storage" in r.stderr
    assert not out_db.exists() and not (tmp_path / "s").exists()


def test_script_missing_recording_message_and_no_database(tmp_path):
    st = tmp_path / "s"
    r = _run(["render", str(tmp_path / "missing.mp4")],
             {"STUDIO_STORAGE_DIR": str(st), "STUDIO_DATABASE_URL": ""})
    assert r.returncode != 0
    assert "recording not found" in r.stderr and "missing.mp4" in r.stderr
    assert "KeyError" not in r.stderr
    assert not (st / "studio.db").exists()


@pytest.mark.ffmpeg
def test_failed_recovery_leaves_no_worker(tmp_path, fixture_path):
    src = tmp_path / "rec"
    src.mkdir()
    clip = src / "a.mkv"
    shutil.copy(fixture_path("cfr_720p30_2a.mkv"), clip)
    r = _run(["recover", str(clip), "--abort-after-worker"],
             {"STUDIO_STORAGE_DIR": str(tmp_path / "s"), "STUDIO_DATABASE_URL": "",
              "STUDIO_SOURCE_ROOTS": str(src), "STUDIO_MIN_FREE_BYTES": str(64 * 1024**2)},
             timeout=300)
    assert r.returncode != 0
    assert "aborted on request" in r.stderr  # the primary error is kept
    pids = [int(p) for p in re.findall(r"started worker pid (\d+)", r.stderr)]
    assert pids, r.stderr[-2000:]
    time.sleep(0.5)
    assert not any(_alive(p) for p in pids)
