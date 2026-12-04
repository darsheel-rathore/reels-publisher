import json
import shutil
import subprocess

import pytest

from publisher.web import app as webapp

GOOD_META = {
    "caption": "Hello world",
    "hashtags": "coding #python",
    "platforms": ["youtube", "facebook"],
    "rights_confirmed": True,
    "ai_generated": False,
    "made_for_kids": False,
    "youtube": {"title": "Hi", "privacy": "unlisted"},
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "REELS_DIR", tmp_path)
    app = webapp.create_app()
    app.config["TESTING"] = True
    return app.test_client()


def auth():
    return {"X-App-Token": webapp.APP_TOKEN}


def make_video(path):
    if shutil.which("ffmpeg") is None:
        path.write_bytes(b"\0" * 100)
        return
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30",
         "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


def test_index_has_token(client):
    r = client.get("/")
    assert r.status_code == 200
    assert webapp.APP_TOKEN.encode() in r.data


def test_mutations_need_token(client):
    r = client.post("/api/reels", data={"meta": json.dumps(GOOD_META)})
    assert r.status_code == 403


def test_foreign_origin_rejected(client):
    r = client.post("/api/reels/x/publish", headers={**auth(), "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_foreign_host_rejected(client):
    r = client.get("/api/reels", headers={"Host": "evil.example"})
    assert r.status_code == 403


def test_path_traversal_blocked(client):
    assert client.get("/api/reels/..%2F..%2Fsecrets").status_code == 404
    assert client.get("/media/_example").status_code == 404


def test_create_check_and_list(client, tmp_path):
    video = tmp_path / "in.mp4"
    make_video(video)
    with video.open("rb") as f:
        r = client.post("/api/reels", headers=auth(), data={
            "meta": json.dumps(GOOD_META), "name": "2026-12-05-test", "video": (f, "clip.mp4"),
        }, content_type="multipart/form-data")
    assert r.status_code == 201, r.data
    assert (tmp_path / "2026-12-05-test" / "video.mp4").exists()

    reels = client.get("/api/reels").get_json()
    assert reels[0]["name"] == "2026-12-05-test"

    meta = client.get("/api/reels/2026-12-05-test").get_json()["meta"]
    assert meta["hashtags"] == ["coding", "python"]
    assert meta["youtube"]["privacy"] == "unlisted"

    check = client.get("/api/reels/2026-12-05-test/check").get_json()
    assert [p["platform"] for p in check["platforms"]] == ["youtube", "facebook"]
    if shutil.which("ffmpeg"):
        assert check["ok"] is True


def test_missing_compliance_answers_reported(client, tmp_path):
    meta = {**GOOD_META, "ai_generated": None, "rights_confirmed": False}
    r = client.post("/api/reels", headers=auth(), data={"meta": json.dumps(meta), "name": "r2"})
    assert r.status_code == 201
    check = client.get("/api/reels/r2/check").get_json()
    assert check["ok"] is False
    assert any("rights_confirmed" in p for p in check["problems"])
    assert any("ai_generated" in p for p in check["problems"])
    # publishing is refused server-side too
    assert client.post("/api/reels/r2/publish", headers=auth(), json={}).status_code == 400


def test_bad_name_rejected(client):
    r = client.post("/api/reels", headers=auth(), data={"meta": json.dumps(GOOD_META), "name": "../x"})
    assert r.status_code == 400
