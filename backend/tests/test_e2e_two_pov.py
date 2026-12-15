"""D-069A: the whole chain on two real-process POVs, through the API and the worker:
import -> sync -> HUD evidence -> incidents -> moments -> POV recommendation -> variant ->
render (main + variant) -> QA -> publish package, and the recordings stay untouched.

The two recordings come from one generated "match": the teammate's OBS started 1.5 s later
(its clock is skewed), so the same round-end banner is at 6.0 s in one file and 4.5 s in the
other, and the teammate's file doesn't cover the clip's first half second (a recording
boundary). Real ffmpeg, real RapidOCR, real Remotion; no GPU (libx264)."""

import hashlib
import importlib.util
import shutil
from pathlib import Path

import pytest

FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
pytestmark = [
    pytest.mark.ffmpeg, pytest.mark.slow, pytest.mark.remotion,
    pytest.mark.skipif(importlib.util.find_spec("rapidocr_onnxruntime") is None
                       or not FONT.exists(), reason="RapidOCR or font missing"),
]
SKEW_S = 1.5
BEEPS = (1.0, 2.7, 4.1, 7.3, 9.9, 11.6)  # comms-like onsets both recordings hear


def _world(path: Path, dur: float) -> None:
    """The match as one continuous recording (main clock = this file's clock)."""
    from studio.media.ffmpeg import run_ffmpeg

    def text(t, x, y, size, when):
        return (f"drawtext=fontfile={FONT}:text='{t}':fontcolor=white:fontsize={size}:"
                f"x={x}:y={y}:enable='between(t,{when[0]},{when[1]})'")
    vf = ",".join([
        text("DEFENDERS WON", "(w-text_w)/2", "h*0.13", 56, (6, 9)),
        text("Alpha", "w*0.74", "h*0.10", 26, (3, 6)),
        "drawbox=x=iw*0.84:y=ih*0.10:w=40:h=24:color=white:t=fill:enable='between(t,3,6)'",
        text("Bravo", "w*0.89", "h*0.10", 26, (3, 6)),
        text("A Site", "w*0.03", "h*0.015", 24, (0, dur)),
        "drawbox=x=0:y=ih*0.4:w=iw*0.2:h=ih*0.2:color=0x8080F0:t=fill:"
        "enable='lt(mod(t,1),0.5)'",  # motion: never a frozen picture
    ])
    beeps = "+".join(f"0.5*sin(2*PI*700*t)*between(t,{b},{b + 0.15})" for b in BEEPS)
    run_ffmpeg(["-f", "lavfi", "-i", f"color=0x303030:s=1280x720:r=30:d={dur}",
                "-f", "lavfi", "-i",
                f"aevalsrc='{beeps}+0.01*(random(0)*2-1)':s=48000:c=stereo:d={dur}",
                "-vf", vf, "-shortest", "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-c:a", "aac", path])


def _cut(src: Path, dst: Path, start: float, dur: float) -> None:
    from studio.media.ffmpeg import run_ffmpeg

    run_ffmpeg(["-ss", str(start), "-i", src, "-t", str(dur), "-c:v", "libx264", "-preset",
                "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", dst])


def _fingerprint(p: Path) -> tuple:
    st = p.stat()
    return st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()


def test_two_pov_chain_through_the_api(storage, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.config import get_settings
    from studio.worker.runner import run_once

    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    get_settings.cache_clear()
    world = tmp_path / "world.mp4"
    _world(world, 14)
    me, mate = clips / "my pov.mp4", clips / "teammate pov.mp4"
    _cut(world, me, 0, 12)
    _cut(world, mate, SKEW_S, 12)
    before = {p.name: _fingerprint(p) for p in (me, mate)}

    def run_all():
        while run_once("w") is not None:
            pass

    with TestClient(create_app()) as c:
        # import both recordings (reference mode: read in place)
        pid = c.post("/api/projects", json={"title": "e2e duo"}).json()["id"]
        m1 = c.post(f"/api/projects/{pid}/media/local", json={"path": str(me)}).json()
        m2 = c.post(f"/api/projects/{pid}/media/local", json={"path": str(mate)}).json()
        run_all()
        for m in (m1, m2):
            assert c.get(f"/api/media/{m['id']}").json()["status"] == "ready"
        comp = c.post(f"/api/projects/{pid}/composition/init",
                      json={"media_id": m1["id"], "in_ms": 1000, "out_ms": 11000}).json()
        comp["sources"].append({"id": "mate", "media_id": m2["id"], "role": "teammate_pov",
                                "sync_offset_ms": 0, "audio_tracks": []})
        assert c.put(f"/api/projects/{pid}/composition", json=comp).status_code == 200

        # sync: the teammate's clock is 1.5 s behind ours
        j = c.post(f"/api/projects/{pid}/sync-suggest", json={"source_id": "mate"}).json()
        run_all()
        sync = c.get(f"/api/jobs/{j['id']}").json()
        assert sync["status"] == "succeeded", sync["error"]
        off = sync["result"]["offset_ms"]
        assert abs(off - (-SKEW_S * 1000)) <= 30, sync["result"]  # other's time − main time

        # HUD evidence on both recordings
        for m in (m1, m2):
            a = c.post(f"/api/media/{m['id']}/analyse", json={}).json()
            run_all()
            job = c.get(f"/api/jobs/{a['id']}").json()
            assert job["status"] == "succeeded", job["error"]
        comp = c.get(f"/api/projects/{pid}/composition").json()
        comp["sources"][1]["sync_offset_ms"] = off
        assert c.put(f"/api/projects/{pid}/composition", json=comp).status_code == 200

        # incidents: each HUD fact is ONE fact seen by both POVs, at the same main-clock time,
        # although it sits 1.5 s apart in the two files
        inc = c.post(f"/api/projects/{pid}/incidents/build").json()
        facts = {f["kind"]: f for i in inc["incidents"] for f in i["facts"]}
        assert set(facts) == {"killfeed_entry", "round_end"}, facts
        for kind, at in (("killfeed_entry", 3000), ("round_end", 6000)):
            f = facts[kind]
            assert sorted(f["povs"]) == ["teammate POV", "your POV"], f
            assert abs(f["main_ms"] - at) <= 500, f
        ev = {(e["kind"], e["source_id"]): e for i in inc["incidents"] for e in i["evidence"]}
        rec_gap = ev[("round_end", "src_main")]["recording_ms"] - \
            ev[("round_end", "mate")]["recording_ms"]
        assert abs(rec_gap - SKEW_S * 1000) <= 500  # apart in the files, together on the clock
        assert all(i["contradictions"] == [] for i in inc["incidents"])

        # a moment candidate anchored on the observed banner, with its evidence
        mom = c.post(f"/api/projects/{pid}/moments/build").json()["moments"]
        assert mom and mom[0]["event_basis"] == "observed"
        assert mom[0]["start_ms"] <= 6000 <= mom[0]["end_ms"]

        # POV recommendation: both POVs see the payoff; the teammate's file starts 0.5 s late
        rec = c.post(f"/api/projects/{pid}/pov/recommend", json={}).json()
        povs = {p_["source_id"]: p_ for p_ in rec["povs"]}
        assert povs["src_main"]["coverage"]["fraction"] == 1.0
        assert povs["mate"]["coverage"]["gaps"] and povs["mate"]["sync"] == "sure"
        assert povs["mate"]["coverage"]["covered"][0] == -off  # its file begins at main 1.5 s

        # a variant from the teammate's angle (dual POV); the Short stays single-POV
        comp = c.get(f"/api/projects/{pid}/composition").json()
        lay = dict(comp["layout"])
        lay["type"] = "dual_pov"
        lay["dual"] = {**lay["dual"], "second_source_id": "mate"}
        comp["variants"] = [{"id": "v_mate", "name": "Both angles", "hooks": comp["hooks"],
                             "title_text": "Both angles", "layout": lay, "music_mode": "off",
                             "music": None, "memes": None, "ducking": None}]
        assert c.put(f"/api/projects/{pid}/composition", json=comp).status_code == 200
        pv = c.get(f"/api/projects/{pid}/preview?variant_id=v_mate").json()["preview"]
        assert pv["second"]["offsetMs"] == off  # the variant's preview has the other POV
        assert c.get(f"/api/projects/{pid}/preview").json()["preview"].get("second") is None

        # render the Short and the variant through the worker
        rs = [c.post(f"/api/projects/{pid}/renders", json=b).json()
              for b in ({}, {"variant_id": "v_mate"})]
        run_all()
        for r in rs:
            done = c.get(f"/api/renders/{r['id']}").json()
            assert done["status"] == "succeeded", done["report"]
            rep = done["report"]
            assert rep["ok"] and rep["encoder"] in ("h264_nvenc", "libx264")
            checks = {ch["name"]: ch for ch in rep["validation"]["checks"]}
            for must in ("duration", "dimensions", "fps", "codec", "audible", "true_peak",
                         "full_decode"):
                assert checks[must]["ok"], checks[must]
            assert rep["duration_ms"] == 10000
            # the publish package for each (nothing is uploaded)
            pk = c.get(f"/api/renders/{r['id']}/package")
            assert pk.status_code == 200 and pk.json()["title"], pk.text


    # the recordings were only read: same bytes, same mtime, nothing written next to them
    assert {p.name: _fingerprint(p) for p in (me, mate)} == before
    assert sorted(p.name for p in clips.iterdir()) == ["my pov.mp4", "teammate pov.mp4"]
    # and no render left scratch behind
    leftovers = [p for p in (storage / "projects").rglob("render-*")]
    assert leftovers == [], leftovers
    shutil.rmtree(clips, ignore_errors=True)
