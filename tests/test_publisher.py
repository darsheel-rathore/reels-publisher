from pathlib import Path

import pytest

from publisher import media
from publisher.media import MediaInfo
from publisher.platforms.linkedin import to_little_text
from publisher.platforms.youtube import build_body
from publisher.post import PostError, load_post

BASE_YAML = """
caption: |
  Hello (world) - test @me
hashtags: [coding, "#python"]
rights_confirmed: true
ai_generated: false
made_for_kids: false
youtube:
  title: "My <title>"
"""


def make_reel(tmp_path: Path, yaml_text: str = BASE_YAML) -> Path:
    folder = tmp_path / "reel"
    folder.mkdir()
    (folder / "post.yaml").write_text(yaml_text, encoding="utf-8")
    (folder / "video.mp4").write_bytes(b"\0" * 100)
    return folder


def test_load_and_caption(tmp_path):
    post = load_post(make_reel(tmp_path))
    assert post.hashtags == ["coding", "python"]
    text = post.text_for("facebook")
    assert text.endswith("#coding #python")
    assert post.youtube_title() == "My title"  # < > stripped


def test_existing_hashtags_not_duplicated(tmp_path):
    post = load_post(make_reel(tmp_path, BASE_YAML.replace("test @me", "test #Coding")))
    assert post.text_for("linkedin").count("#coding") + post.text_for("linkedin").count("#Coding") == 1


def test_rights_gate(tmp_path):
    with pytest.raises(PostError) as exc:
        load_post(make_reel(tmp_path, BASE_YAML.replace("rights_confirmed: true", "")))
    assert any("rights_confirmed" in p for p in exc.value.problems)


def test_explicit_booleans_required(tmp_path):
    with pytest.raises(PostError) as exc:
        load_post(make_reel(tmp_path, BASE_YAML.replace("made_for_kids: false\n", "")))
    assert any("made_for_kids" in p for p in exc.value.problems)


def test_ai_label_and_youtube_flags(tmp_path):
    post = load_post(make_reel(tmp_path, BASE_YAML.replace("ai_generated: false", "ai_generated: true")))
    assert post.text_for("linkedin").startswith("AI-generated")
    body = build_body(post)
    assert body["status"]["containsSyntheticMedia"] is True
    assert body["status"]["selfDeclaredMadeForKids"] is False


def test_linkedin_little_text():
    out = to_little_text("Hi (all) @x #python_tips #हिंदी done*")
    assert r"\(all\)" in out
    assert r"\@x" in out
    assert r"{hashtag|\#|python\_tips}" in out
    assert r"{hashtag|\#|हिंदी}" in out
    assert out.endswith(r"done\*")


def test_media_checks():
    reel = MediaInfo(duration=30, width=1080, height=1920, size=20 * media.MB, fps=30, vcodec="h264")
    for p in ("youtube", "linkedin", "facebook"):
        errors, _ = media.check(p, reel)
        assert errors == []
    long_wide = MediaInfo(duration=200, width=1920, height=1080, size=50 * media.MB, fps=30, vcodec="h264")
    _, warns = media.check("youtube", long_wide)
    assert any("not a Short" in w for w in warns)
    assert not media.facebook_uses_reels(long_wide)
    tiny = MediaInfo(duration=1, width=1080, height=1920, size=10 * 1024, fps=30, vcodec="h264")
    errors, _ = media.check("linkedin", tiny)
    assert len(errors) == 2
