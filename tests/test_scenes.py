"""Scene detection and frame batches on fixtures with known cuts."""

import asyncio
import subprocess

import pytest

from yci.media import MediaError
from yci.scenes import detect_scenes, plan_frames


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def cut_videos(media_dir):
    # Hard cuts at 3.0 s and 6.0 s: red, blue, then a test pattern.
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=320x240:d=3:r=25",
           "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=3:r=25",
           "-f", "lavfi", "-i", "testsrc=s=320x240:d=2:r=25",
           "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(media_dir / "cuts.mp4"))
    # A 3-frame white flash at 2.0 s inside red: one change, not two scenes.
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=320x240:d=2:r=25",
           "-f", "lavfi", "-i", "color=c=white:s=320x240:d=0.12:r=25",
           "-f", "lavfi", "-i", "color=c=red:s=320x240:d=2:r=25",
           "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(media_dir / "flash.mp4"))
    return media_dir


def run(coro):
    return asyncio.run(coro)


def centre_rgb(jpeg):
    out = subprocess.run(["ffmpeg", "-v", "error", "-f", "mjpeg", "-i", "pipe:0", "-vf",
                          "format=rgb24,crop=2:2:iw/2:ih/2", "-f", "rawvideo", "-pix_fmt",
                          "rgb24", "pipe:1"], input=jpeg, capture_output=True, check=True)
    return tuple(out.stdout[:3])


def test_cuts_found_at_the_right_times(service, cut_videos):
    rec = service.media.import_file(str(cut_videos / "cuts.mp4"))
    seen = []
    result = run(detect_scenes(rec, service.settings, 0.3, seen.append))
    s = result["scenes"]
    assert [x["scene_id"] for x in s] == ["s1", "s2", "s3"]
    assert [x["start_seconds"] for x in s] == pytest.approx([0, 3.0, 6.0], abs=0.08)
    assert s[-1]["end_seconds"] == pytest.approx(8.0, abs=0.08)
    assert s[0]["cut_score"] is None and s[1]["cut_score"] >= 0.3
    assert "fades" in result["note"]
    assert run(detect_scenes(rec, service.settings, 0.3))["from_cache"] is True
    # A stricter setting misses the low-contrast red-to-blue cut (score about 0.4).
    strict = run(detect_scenes(rec, service.settings, 0.6))
    assert strict["scene_count"] == 2
    # ...but it is listed as a possible cut, not lost.
    assert [c["at_seconds"] for c in strict["possible_cuts"]] == pytest.approx([3.0], abs=0.08)


def test_flash_is_not_two_extra_scenes(service, cut_videos):
    rec = service.media.import_file(str(cut_videos / "flash.mp4"))
    result = run(detect_scenes(rec, service.settings, 0.3))
    assert result["scene_count"] <= 2  # the flash's in- and out-cuts are 0.12 s apart


def test_no_cuts_is_one_scene(service, media_dir):
    rec = service.media.import_file(str(media_dir / "silent.mov"))  # one continuous shot
    result = run(detect_scenes(rec, service.settings, 0.3))
    assert result["scene_count"] == 1 and result["scenes"][0]["start_seconds"] == 0


def test_per_scene_frames_show_each_scene(service, cut_videos):
    rec = service.media.import_file(str(cut_videos / "cuts.mp4"))
    with pytest.raises(MediaError) as e:
        plan_frames(rec, service.settings, timestamps=None, every_seconds=None,
                    per_scene=True, start_scene=1, start_seconds=0)
    assert e.value.code == "no_scenes"
    run(detect_scenes(rec, service.settings, 0.3))
    plan, page = plan_frames(rec, service.settings, timestamps=None, every_seconds=None,
                             per_scene=True, start_scene=1, start_seconds=0)
    assert [p["scene_id"] for p in plan] == ["s1", "s2", "s3"] and page == {}
    assert [p["seconds"] for p in plan] == pytest.approx([1.5, 4.5, 7.0], abs=0.08)
    colours = [centre_rgb(service.frame_evidence(rec["media_id"], p["seconds"], 768)[0])
               for p in plan[:2]]
    r, g, b = colours[0]
    assert r > 200 and b < 60          # s1 is red
    r, g, b = colours[1]
    assert b > 200 and r < 60          # s2 is blue
    _, meta = service.frame_evidence(rec["media_id"], plan[1]["seconds"], 768)
    assert meta["evidence_id"].endswith("_f00004500")


def test_batch_limits_and_paging(service, cut_videos):
    rec = service.media.import_file(str(cut_videos / "cuts.mp4"))
    plan, page = plan_frames(rec, service.settings, timestamps=None, every_seconds=0.25,
                             per_scene=False, start_scene=1, start_seconds=0)
    assert len(plan) == 24 and page["next_start_seconds"] == pytest.approx(6.0)
    plan2, page2 = plan_frames(rec, service.settings, timestamps=None, every_seconds=0.25,
                               per_scene=False, start_scene=1,
                               start_seconds=page["next_start_seconds"])
    assert plan2[0]["seconds"] == pytest.approx(6.0) and page2 == {}
    for kwargs, code in (
        (dict(timestamps=[0.5] * 25, every_seconds=None, per_scene=False), "too_many_frames"),
        (dict(timestamps=[9.0], every_seconds=None, per_scene=False), "bad_timestamp"),
        (dict(timestamps=[1.0], every_seconds=2.0, per_scene=False), "bad_request"),
        (dict(timestamps=None, every_seconds=None, per_scene=False), "bad_request"),
    ):
        with pytest.raises(MediaError) as e:
            plan_frames(rec, service.settings, start_scene=1, start_seconds=0, **kwargs)
        assert e.value.code == code


def test_scene_frames_validate_in_a_description(service, cut_videos):
    from test_descriptions import UNKNOWN, obs
    rec = service.media.import_file(str(cut_videos / "cuts.mp4"))
    scenes = run(detect_scenes(rec, service.settings, 0.3))["scenes"]
    evs = [service.frame_evidence(rec["media_id"], (s["start_seconds"] + s["end_seconds"]) / 2,
                                  768)[1]["evidence_id"] for s in scenes]
    doc = {"schema_version": "1.0", "kind": "video", "asset_id": rec["media_id"],
           "source": {"type": "local_file", "media_id": rec["media_id"]},
           "metadata": {"duration_seconds": rec["metadata"]["duration_seconds"],
                        "width": 320, "height": 240, "has_audio": False},
           "scenes": [{"scene_id": s["scene_id"], "start_seconds": s["start_seconds"],
                       "end_seconds": s["end_seconds"], "evidence_ids": [ev],
                       "description": obs("A plain frame.", ev)}
                      for s, ev in zip(scenes, evs)],
           "transcript": {"status": "no_audio_track", "music": UNKNOWN,
                          "sound_effects": UNKNOWN},
           "creative_analysis": {k: UNKNOWN for k in ("hook", "structure", "pacing",
                                                      "format_and_style", "call_to_action")},
           "limitations": ["One frame per scene."]}
    assert service.validate(doc)["valid"], service.validate(doc)["errors"]
    doc["scenes"][0]["evidence_ids"] = [evs[2]]  # a frame from another scene
    assert "outside this scene" in str(service.validate(doc)["errors"])
