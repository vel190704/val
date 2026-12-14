"""Version history (phase D)."""

import shutil
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient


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


@pytest.fixture
def project(client, fixture_path):
    src = client.clips / "a.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "v"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
    return pid, c


def _age_versions(minutes):
    from sqlmodel import select

    from studio.db.models import CompositionVersion
    from studio.db.session import session_scope

    with session_scope() as s:
        for v in s.exec(select(CompositionVersion)).all():
            v.created_at = v.created_at - timedelta(minutes=minutes)
            s.add(v)
        s.commit()


@pytest.mark.ffmpeg
def test_autosave_named_and_restore(client, project):
    pid, c = project
    put = lambda doc: client.put(f"/api/projects/{pid}/composition", json=doc)  # noqa: E731
    c["title_bar"]["text"] = "one"
    assert put(c).status_code == 200
    vs = client.get(f"/api/projects/{pid}/versions").json()
    assert [v["label"] for v in vs] == ["autosave"]  # the state before the first edit
    c["title_bar"]["text"] = "two"
    put(c)
    assert len(client.get(f"/api/projects/{pid}/versions").json()) == 1  # < 5 min: no new one
    _age_versions(6)
    c["title_bar"]["text"] = "three"
    put(c)
    vs = client.get(f"/api/projects/{pid}/versions").json()
    assert len(vs) == 2 and vs[0]["auto"]
    assert client.get(f"/api/versions/{vs[0]['id']}").json()["title_bar"]["text"] == "two"

    named = client.post(f"/api/projects/{pid}/versions", json={"label": "good cut"}).json()
    assert named["label"] == "good cut" and not named["auto"]
    assert named["summary"]["clip_ms"] == 3000
    c["title_bar"]["text"] = "four"
    put(c)
    back = client.post(f"/api/versions/{named['id']}/restore").json()
    assert back["title_bar"]["text"] == "three"
    assert client.get(f"/api/projects/{pid}/composition").json()["title_bar"]["text"] == "three"
    labels = [v["label"] for v in client.get(f"/api/projects/{pid}/versions").json()]
    assert labels[0] == "before restoring “good cut”"
    newest = client.get(f"/api/projects/{pid}/versions").json()[0]["id"]
    assert client.get(f"/api/versions/{newest}").json()["title_bar"]["text"] == "four"
    assert client.delete(f"/api/versions/{named['id']}").status_code == 204


@pytest.mark.ffmpeg
def test_only_the_newest_autosaves_are_kept(client, project):
    from studio import versions

    pid, c = project
    for i in range(versions.AUTO_KEEP + 5):
        _age_versions(6)
        c["title_bar"]["text"] = f"t{i}"
        client.put(f"/api/projects/{pid}/composition", json=c)
    client.post(f"/api/projects/{pid}/versions", json={"label": "keep me"})
    vs = client.get(f"/api/projects/{pid}/versions").json()
    assert sum(v["auto"] for v in vs) == versions.AUTO_KEEP
    assert any(v["label"] == "keep me" for v in vs)
