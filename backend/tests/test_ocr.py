"""M4: OCR parsing / merging / matching (pure), chat-card + privacy schema rules, and the OCR jobs
through the API with a fake engine (the real one is an optional extra)."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio import ocr
from studio.ocr import OcrBox, Row


def box(text, y, x=0.0, conf=0.95, h=20.0):
    return OcrBox(text, conf, x, y, x + 10 * len(text), y + h)


# ---------- parsing ----------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("(Team) JettMain: one shot B", ("team", "JettMain", "one shot B")),
        ("[All] randomguy : gg ez", ("all", "randomguy", "gg ez")),
        ("(Party) Sova Lineups: rotate", ("party", "Sova Lineups", "rotate")),
        ("JettMain (Team): bro what", ("team", "JettMain", "bro what")),
        ("(Tearn) JettMain: ocr typo in the tag", ("team", "JettMain", "ocr typo in the tag")),
        ("(A1l) x_y: still all chat", ("all", "x_y", "still all chat")),
    ],
)
def test_parse_chat_line(text, expected):
    line = ocr.parse_chat_line(text)
    assert line is not None
    assert (line.channel, line.sender, line.message) == expected


@pytest.mark.parametrize(
    "text",
    ["JettMain killed Sage", "SPIKE PLANTED", "no colon (Team) here", "(Team) : empty name", ""],
)
def test_untagged_or_broken_lines_are_ignored(text):
    assert ocr.parse_chat_line(text) is None


def test_group_rows_joins_split_boxes_left_to_right():
    rows = ocr.group_rows(
        [
            box("one shot B", 102, x=200),
            box("(Team)", 100, x=0),
            box("JettMain:", 101, x=80),
            box("(All) other: hi", 140, x=0, conf=0.7),
        ]
    )
    assert [r.text for r in rows] == ["(Team) JettMain: one shot B", "(All) other: hi"]
    assert rows[1].conf == 0.7


def test_merge_chat_dedupes_and_keeps_best_reading():
    frames = [
        (0, [Row("(Team) JettMain: one shot B", 0.80, 10)]),
        (500, [Row("(Team) JettMain: one shot 8", 0.70, 10), Row("(All) foe: ez", 0.9, 30)]),
        (1000, [Row("(Team) JettMain: one shot B", 0.97, 10), Row("(All) foe: ez", 0.92, 30)]),
        (1500, [Row("(Team) noise: blurry", 0.3, 50)]),  # below min_conf
    ]
    d = ocr.merge_chat(frames)
    assert [(x.sender, x.message, x.first_ms, x.last_ms, x.frames) for x in d] == [
        ("JettMain", "one shot B", 0, 1000, 3),
        ("foe", "ez", 500, 1000, 2),
    ]
    assert d[0].conf == 0.97 and not d[0].uncertain
    single = ocr.merge_chat([(0, [Row("(Team) a: once only", 0.99, 0)])])
    assert single[0].uncertain  # seen in one frame only


def test_match_player_ignores_tag_and_small_ocr_errors():
    players = [("p1", "JettMain#123"), ("p2", "SovaLineups#EUW")]
    assert ocr.match_player("JettMain", players)[0] == "p1"
    assert ocr.match_player("JettMa1n", players)[0] == "p1"
    assert ocr.match_player("S0vaLineups", players)[0] == "p2"
    assert ocr.match_player("Totally Different", players)[0] is None


def test_scoreboard_names_skip_headers_and_numbers():
    rows = [
        Row("AGENT", 0.99, 0),
        Row("ACS", 0.99, 0),
        Row("JettMa1n 245 18 / 9 / 4 3,900", 0.9, 50),
        Row("stranger 120 5 / 12 / 3", 0.9, 90),
        Row("3,900", 0.9, 120),
        Row("JettMain 245", 0.9, 150),  # duplicate of the first name
    ]
    c = ocr.scoreboard_names(rows, [("p1", "JettMain#123")])
    assert [(n.text, n.player_id) for n in c] == [("JettMa1n", "p1"), ("stranger", None)]
    assert c[0].username == "JettMain#123"


def test_frame_args():
    a = ocr.sample_frames_args(Path("in.mkv"), 1500, 4000, ocr.CHAT_REGION, 2, Path("o/f%05d.png"))
    assert a[:6] == ["-ss", "1.500", "-t", "4.000", "-i", Path("in.mkv")]
    assert "fps=2" in a[7] and "crop=iw*0.3600:ih*0.3000:iw*0.0100:ih*0.5500" in a[7]
    assert ocr.frame_grab_args(Path("x.mkv"), 2500, Path("f.png"))[:2] == ["-ss", "2.500"]


def test_engine_missing_gives_install_hint(monkeypatch):
    import builtins

    real = builtins.__import__

    def no_rapid(name, *a, **k):
        if name.startswith("rapidocr"):
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_rapid)
    monkeypatch.setattr(ocr, "_rapid", None)
    ocr.set_engine(None)
    with pytest.raises(ocr.OcrUnavailable, match="sync --extra ocr"):
        ocr.get_engine()


def test_real_engine_reads_a_chat_line(tmp_path):
    """Smoke test of the installed RapidOCR (the `ocr` extra) on a drawn chat line."""
    pytest.importorskip("rapidocr_onnxruntime")
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 120), (20, 24, 30))
    font = ImageFont.load_default(size=40)
    ImageDraw.Draw(img).text((20, 35), "(Team) Jett: rotate B now", fill=(240, 240, 240), font=font)
    path = tmp_path / "chat.png"
    img.save(path)
    ocr.set_engine(None)
    rows = ocr.group_rows(ocr.get_engine().read(path))
    lines = [ocr.parse_chat_line(r.text) for r in rows]
    line = next(x for x in lines if x)
    assert line.sender.lower() == "jett"
    assert "rotate" in line.message.lower()


# ---------- schema ----------


def _comp(**extra):
    from studio.schema import Composition

    base = {
        "project": {"id": "p", "title": "t"},
        "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 5000},
        "roster": {"players": [{"player_id": "pl1", "username": "Jett#1", "agent_id": "jett"}]},
    }
    base.update(extra)
    return Composition.model_validate(base)


def test_chat_card_and_blur_box_schema():
    c = _comp(
        overlays=[
            {"id": "c1", "type": "chat_card", "start_ms": 0, "end_ms": 2000,
             "sender_username": "Jett", "sender_player_id": "pl1", "message": "hi"},
            {"id": "c2", "type": "chat_card", "start_ms": 0, "end_ms": 2000,
             "sender_username": "random", "message": "gg", "channel": "all"},
            {"id": "b1", "type": "blur_box", "start_ms": 0, "end_ms": 5000,
             "x": 0.6, "y": 0.1, "w": 0.3, "h": 0.05},
        ],
        privacy={"hide_non_friends": True, "mode": "blur"},
    )
    assert c.privacy.mode == "blur"
    assert c.overlays[0].position == "middle"
    with pytest.raises(ValueError, match="sender not in roster"):
        _comp(overlays=[{"id": "c1", "type": "chat_card", "start_ms": 0, "end_ms": 2000,
                         "sender_username": "x", "sender_player_id": "nobody", "message": "m"}])
    with pytest.raises(ValueError):
        _comp(overlays=[{"id": "b", "type": "blur_box", "start_ms": 0, "end_ms": 10,
                         "x": 0.1, "y": 0.1, "w": 0, "h": 0.1}])


def test_old_projects_get_default_privacy():
    assert _comp().privacy.hide_non_friends is False


# ---------- API + jobs with a fake engine ----------


class FakeEngine:
    """Pretends to read the chat box: frame n shows the lines visible at that time."""

    def __init__(self):
        self.calls = []

    def read(self, image: Path):
        self.calls.append(image)
        assert image.exists() and image.stat().st_size > 0
        if image.name == "frame.png":  # scoreboard grab
            return [box("JettMa1n", 10, x=0), box("245 18 / 9 / 4", 10, x=300),
                    box("enemyguy", 60, x=0), box("ACS", 0, x=200)]
        n = int(image.stem[1:])
        out = []
        if n >= 1:
            out += [box("(Team)", 10, x=0), box("JettMain: rotate B", 11, x=70)]
        if n >= 3:
            out += [box("(All) enemyguy: ez", 50, x=0, conf=0.9)]
        return out


@pytest.fixture
def client(storage, tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings

    get_settings.cache_clear()
    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        c.clips = clips
        yield c
    ocr.set_engine(None)


def _run_all():
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass


@pytest.mark.ffmpeg
def test_chat_and_scoreboard_ocr_jobs(client, fixture_path):
    eng = FakeEngine()
    ocr.set_engine(eng)
    src = client.clips / "match.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pl = client.post("/api/players", json={"username": "JettMain#123"}).json()
    pid = client.post("/api/projects", json={"title": "chat"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    assert client.post(f"/api/projects/{pid}/ocr/chat", json={}).status_code == 409  # no clip yet
    _run_all()
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
    c["roster"]["players"] = [{"player_id": pl["id"], "username": pl["username"],
                               "agent_id": "jett", "is_friend": True, "team": "ally"}]
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200

    bad = client.post(f"/api/projects/{pid}/ocr/chat",
                      json={"region": {"x": 0.8, "y": 0, "w": 0.5, "h": 0.2}})
    assert bad.status_code == 422
    j = client.post(f"/api/projects/{pid}/ocr/chat", json={"fps": 2}).json()
    _run_all()
    job = client.get(f"/api/jobs/{j['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    r = job["result"]
    assert r["frames"] == 6  # 3 s at 2 fps
    d = r["drafts"]
    assert [(x["sender"], x["message"], x["channel"], x["first_ms"]) for x in d] == [
        ("JettMain", "rotate B", "team", 500),
        ("enemyguy", "ez", "all", 1500),
    ]
    assert d[0]["player_id"] == pl["id"] and d[1]["player_id"] is None

    # scoreboard: a frame of the recording, and validation of the screenshot path
    assert client.post(f"/api/projects/{pid}/ocr/scoreboard", json={}).status_code == 422
    assert client.post(f"/api/projects/{pid}/ocr/scoreboard",
                       json={"path": "/etc/passwd"}).status_code in (403, 404)
    j = client.post(f"/api/projects/{pid}/ocr/scoreboard", json={"at_ms": 1000}).json()
    _run_all()
    job = client.get(f"/api/jobs/{j['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    cands = job["result"]["candidates"]
    assert [(x["text"], x["player_id"]) for x in cands] == [("JettMa1n", pl["id"]),
                                                            ("enemyguy", None)]
    # temp frames are cleaned up
    from studio.config import get_settings

    work = get_settings().project_dir(pid) / "work"
    assert not [p for p in work.glob("*") if p.name.startswith(("chat-", "scoreboard-"))]


@pytest.mark.ffmpeg
def test_chat_ocr_job_with_the_real_engine(client, fixture_path, tmp_path):
    """The installed RapidOCR end to end: chat drawn into the chat area of a recording."""
    pytest.importorskip("rapidocr_onnxruntime")
    import subprocess

    from PIL import Image, ImageDraw, ImageFont

    w, h = 1280, 720
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    font = ImageFont.load_default(size=26)
    x0, y0 = int(0.02 * w), int(0.62 * h)
    d.rectangle((x0 - 6, y0 - 6, x0 + 420, y0 + 80), fill=(10, 12, 16, 230))
    d.text((x0, y0), "(Team) JettMain: rotate B", fill=(240, 240, 240, 255), font=font)
    d.text((x0, y0 + 40), "(All) enemyguy: ez", fill=(240, 240, 240, 255), font=font)
    png = tmp_path / "chat.png"
    overlay.save(png)
    src = client.clips / "match.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(fixture_path("cfr_720p30_2a.mkv")),
                    "-i", str(png), "-filter_complex", "[0:v][1:v]overlay", "-map", "0:a",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy", str(src)],
                   check=True)

    ocr.set_engine(None)
    pl = client.post("/api/players", json={"username": "JettMain#123"}).json()
    pid = client.post("/api/projects", json={"title": "real ocr"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    _run_all()
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 2000}).json()
    c["roster"]["players"] = [{"player_id": pl["id"], "username": pl["username"],
                               "agent_id": "jett", "is_friend": True, "team": "ally"}]
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    j = client.post(f"/api/projects/{pid}/ocr/chat", json={"fps": 1}).json()
    _run_all()
    job = client.get(f"/api/jobs/{j['id']}").json()
    assert job["status"] == "succeeded", job["error"]
    got = {(x["sender"], x["channel"]): x for x in job["result"]["drafts"]}
    assert got[("JettMain", "team")]["player_id"] == pl["id"]
    assert "rotate" in got[("JettMain", "team")]["message"].lower()
    assert ("enemyguy", "all") in got
