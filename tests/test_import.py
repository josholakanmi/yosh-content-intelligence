import os

import pytest

from yci.config import MB, Settings
from yci.media import MediaError
from yci.service import Service


def code_of(service, path) -> str:
    with pytest.raises(MediaError) as info:
        service.media.import_file(str(path))
    return info.value.code


def test_video_import_reads_real_metadata(service, media_dir):
    rec = service.media.import_file(str(media_dir / "clip.mp4"))
    m = rec["metadata"]
    assert rec["kind"] == "video" and rec["media_id"].startswith("vid_")
    assert (m["width"], m["height"]) == (320, 240)
    assert m["duration_seconds"] == pytest.approx(6.0, abs=0.1)
    assert m["fps"] == 25 and m["has_audio"] is True and m["audio_codec"] == "aac"


def test_silent_and_webm_video(service, media_dir):
    silent = service.media.import_file(str(media_dir / "silent.mov"))["metadata"]
    assert silent["has_audio"] is False and (silent["width"], silent["height"]) == (240, 426)
    webm = service.media.import_file(str(media_dir / "clip.webm"))["metadata"]
    assert webm["video_codec"] == "vp9"


@pytest.mark.parametrize("name,size", [("big.png", (3000, 1500)), ("photo.jpg", (640, 480)),
                                       ("pic.webp", (1, 1))])
def test_image_import(service, media_dir, name, size):
    rec = service.media.import_file(str(media_dir / name))
    assert rec["kind"] == "image"
    assert (rec["metadata"]["width"], rec["metadata"]["height"]) == size


def test_same_file_same_id_and_survives_restart(settings, media_dir):
    a = Service(settings).media.import_file(str(media_dir / "photo.jpg"))
    restarted = Service(settings)
    assert restarted.media.get(a["media_id"])["sha256"] == a["sha256"]


@pytest.mark.parametrize("name,code", [
    ("fake.mp4", "type_mismatch"),
    ("empty.png", "empty_file"),
    ("notes.txt", "unsupported_type"),
    ("renamed.jpg", "type_mismatch"),
    ("truncated.mp4", "unreadable_media"),
    ("missing.mp4", "not_found"),
])
def test_bad_files_refused(service, media_dir, name, code):
    assert code_of(service, media_dir / name) == code


def test_relative_and_traversal_paths(service, media_dir, outside_dir):
    assert code_of(service, "clip.mp4") == "invalid_path"
    sneaky = f"{media_dir}/../{outside_dir.name}/secret.png"
    assert code_of(service, sneaky) in ("outside_approved_roots", "not_found")
    assert code_of(service, outside_dir / "secret.png") == "outside_approved_roots"


def test_symlink_out_of_root_refused(service, media_dir, outside_dir):
    link = media_dir / "link.png"
    try:
        os.symlink(outside_dir / "secret.png", link)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        # Restricted Windows accounts cannot create symlinks. Substitute only
        # OS link resolution, leaving Path.resolve and the root checks intact.
        from unittest.mock import patch
        target = outside_dir / "secret.png"
        with patch("os.path.realpath", return_value=str(target)) as resolve:
            assert code_of(service, link) == "outside_approved_roots"
            resolve.assert_called_once()
        return
    try:
        assert code_of(service, link) == "outside_approved_roots"
    finally:
        link.unlink()


def test_limits(media_dir, tmp_path):
    s = Settings(media_roots=[media_dir], output_root=tmp_path / "o", work_root=tmp_path / "w",
                 max_video_seconds=5, max_media_bytes=1 * MB)
    svc = Service(s)
    assert code_of(svc, media_dir / "clip.mp4") == "too_long"
    big = media_dir / "big.png"
    if big.stat().st_size > MB:
        assert code_of(svc, big) == "too_large"


def test_changed_file_needs_reimport(service, media_dir, tmp_path):
    path = media_dir / "copy.jpg"
    path.write_bytes((media_dir / "photo.jpg").read_bytes())
    rec = service.media.import_file(str(path))
    with path.open("ab") as f:
        f.write(b"\0")
    with pytest.raises(MediaError) as info:
        service.media.get(rec["media_id"])
    assert info.value.code == "media_changed"
    path.unlink()
    with pytest.raises(MediaError) as info:
        service.media.get(rec["media_id"])
    assert info.value.code == "media_missing"


def test_image_sent_to_host_is_scaled_jpeg(service, media_dir):
    rec = service.media.import_file(str(media_dir / "big.png"))
    jpeg, meta = service.image_evidence(rec["media_id"])
    assert jpeg[:2] == b"\xff\xd8" and meta["evidence_id"] == f"ev_{rec['media_id']}_image"
    from yci.media import ffprobe  # read the sent copy's size back
    tmp = media_dir / "_sent.jpg"
    tmp.write_bytes(jpeg)
    try:
        s = ffprobe(tmp)["streams"][0]
        assert (s["width"], s["height"]) == (1568, 784)
    finally:
        tmp.unlink()


def test_frames_match_timestamps(service, media_dir):
    rec = service.media.import_file(str(media_dir / "clip.mp4"))
    red, m1 = service.frame_evidence(rec["media_id"], 1.0)
    blue, m2 = service.frame_evidence(rec["media_id"], 4.5)
    assert m1["evidence_id"].endswith("_f00001000") and m2["timestamp_seconds"] == 4.5
    from yci.media import MediaError as E
    with pytest.raises(E):
        service.frame_evidence(rec["media_id"], 6.5)
    # The fixture is red then blue: check the colour of the middle pixel of each frame.
    import subprocess
    def centre_rgb(jpeg):
        out = subprocess.run(["ffmpeg", "-v", "error", "-f", "mjpeg", "-i", "pipe:0", "-vf",
                              "format=rgb24,crop=2:2:iw/2:ih/2", "-f", "rawvideo", "-pix_fmt", "rgb24",
                              "pipe:1"], input=jpeg, capture_output=True, check=True).stdout
        return tuple(out[:3])
    r, g, b = centre_rgb(red)
    assert r > 200 and b < 60
    r, g, b = centre_rgb(blue)
    assert b > 200 and r < 60


def test_temp_cleanup_keeps_exports(service, settings):
    tmp = service.settings.work_root / "tmp"
    tmp.mkdir()
    old, new = tmp / "old.jpg", tmp / "new.jpg"
    old.write_bytes(b"x"), new.write_bytes(b"x")
    os.utime(old, (0, 0))
    assert service.cleanup_temp() == 1
    assert not old.exists() and new.exists()
