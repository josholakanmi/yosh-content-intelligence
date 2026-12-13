"""Transcription with the real whisper.cpp and model (skipped if they are not installed)."""

import asyncio
import sys
import shutil
import subprocess
from pathlib import Path

import pytest

from yci.config import Settings
from yci.jobs import Jobs
from yci.media import MediaError
from yci.service import Service
from yci.tools import find
from yci.transcribe import transcribe

DEFAULTS = Settings.from_env()
HAVE_STT = bool(find(DEFAULTS.whisper_cli)) and DEFAULTS.whisper_model.is_file() \
    and DEFAULTS.vad_model.is_file()
needs_stt = pytest.mark.skipif(not HAVE_STT, reason="whisper-cli or models not installed")

SENTENCE = ("Welcome to Yosh Studio. Today we test transcription. The quick brown fox jumps "
            "over the lazy dog. Thanks for watching, and see you tomorrow.")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, timeout=45)


@pytest.fixture(scope="session")
def stt_dir(media_dir, tmp_path_factory):
    """Generate real English speech starting at 2 s, plus a silent audio track."""
    d = media_dir
    tmp = tmp_path_factory.mktemp("speech")
    if shutil.which("say"):
        speech = tmp / "speech.aiff"
        subprocess.run(["say", "-o", str(speech), SENTENCE], check=True)
    else:
        speech = tmp / "speech.wav"
        ffmpeg("-f", "lavfi", "-i", f"flite=text='{SENTENCE}':voice=slt", str(speech))
    # Bound both tracks and avoid encoder lookahead stalls on Windows.
    ffmpeg("-f", "lavfi", "-i", "color=c=black:s=320x240:d=12:r=25", "-i",
           str(speech), "-af", "adelay=2000:all=1,apad=whole_dur=12", "-t", "12",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-ar", "48000", str(d / "speech.mp4"))
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=320x240:d=6:r=25", "-f", "lavfi", "-i",
           "anullsrc=r=44100:cl=stereo:d=6", "-t", "6", "-c:v", "libx264",
           "-pix_fmt", "yuv420p", "-c:a", "aac", str(d / "quiet.mp4"))
    return d


def run(coro):
    return asyncio.run(coro)


@needs_stt
def test_speech_is_transcribed_with_timestamps(service, stt_dir):
    rec = service.media.import_file(str(stt_dir / "speech.mp4"))
    seen = []
    result = run(transcribe(rec, service.settings, seen.append))
    assert result["status"] == "available" and result["language"] == "en"
    text = " ".join(s["text"] for s in result["segments"]).lower()
    assert "quick brown fox" in text and "lazy dog" in text
    first, last = result["segments"][0], result["segments"][-1]
    assert first["segment_id"] == "t1"
    assert 1.5 <= first["start_seconds"] <= 2.6  # speech starts at 2 s
    assert last["end_seconds"] <= 12.0
    assert "does not establish whether there is music" in result["note"]
    again = run(transcribe(rec, service.settings))
    assert again["from_cache"] is True and again["segments"] == result["segments"]


@needs_stt
@pytest.mark.parametrize("name", ["quiet.mp4", "clip.mp4"])  # silent track; steady tone
def test_no_speech_is_not_invented(service, stt_dir, name):
    rec = service.media.import_file(str(stt_dir / name))
    result = run(transcribe(rec, service.settings))
    assert result["status"] == "no_speech_detected", result["segments"]
    assert result["segments"] == [] and result["language"] is None


def test_video_without_audio_track(service, media_dir):
    rec = service.media.import_file(str(media_dir / "silent.mov"))
    result = run(transcribe(rec, service.settings))
    assert result["status"] == "no_audio_track" and result["elapsed_seconds"] == 0.0


def test_missing_model_and_silent_failure(media_dir, tmp_path, monkeypatch):
    base = dict(media_roots=[media_dir], output_root=tmp_path / "o", work_root=tmp_path / "w",
                bridge_port=0)
    svc = Service(Settings(**base, whisper_model=tmp_path / "nope.bin"))
    rec = svc.media.import_file(str(media_dir / "clip.mp4"))
    with pytest.raises(MediaError) as e:
        run(transcribe(rec, svc.settings))
    assert e.value.code == "missing_model"

    # A transcriber that exits 0 without writing anything must not look like "no speech".
    from yci import transcribe as module
    real_run = module._run

    async def run_without_transcript(cmd, **kwargs):
        if cmd[0] == sys.executable:
            cmd = [sys.executable, "-c", "pass"]
        return await real_run(cmd, **kwargs)

    monkeypatch.setattr(module, "_run", run_without_transcript)
    model = tmp_path / "m.bin"
    model.write_bytes(b"x")
    svc = Service(Settings(**base, whisper_cli=sys.executable, whisper_model=model,
                           vad_model=model))
    rec = svc.media.import_file(str(media_dir / "clip.mp4"))
    with pytest.raises(MediaError) as e:
        run(transcribe(rec, svc.settings))
    assert e.value.code == "transcription_failed"


def test_jobs_poll_dedupe_and_fail():
    async def go():
        jobs = Jobs()
        gate = asyncio.Event()

        async def slow(progress):
            progress(40)
            await gate.wait()
            return {"ok": True}

        job = jobs.start("transcription", "vid_1", slow)
        assert jobs.start("transcription", "vid_1", slow) is job  # same work, same job
        view = await jobs.wait(job["job_id"], 0.1)
        assert view["status"] == "running" and view["progress"] == 40 and "note" in view
        gate.set()
        view = await jobs.wait(job["job_id"], 5)
        assert view["status"] == "done" and view["result"] == {"ok": True}

        async def bad(progress):
            raise MediaError("transcription_failed", "nope")
        view = await jobs.wait(jobs.start("transcription", "vid_2", bad)["job_id"], 5)
        assert view["status"] == "failed" and view["error"]["code"] == "transcription_failed"
        with pytest.raises(MediaError):
            await jobs.wait("job_missing", 0)
    run(go())


@needs_stt
def test_description_transcript_must_match(service, stt_dir):
    from test_descriptions import UNKNOWN, obs
    rec = service.media.import_file(str(stt_dir / "speech.mp4"))
    tr = run(transcribe(rec, service.settings))
    _, f = service.frame_evidence(rec["media_id"], 3.0)
    ev = f["evidence_id"]
    doc = {
        "schema_version": "1.0", "kind": "video", "asset_id": rec["media_id"],
        "source": {"type": "local_file", "media_id": rec["media_id"]},
        "metadata": {"duration_seconds": rec["metadata"]["duration_seconds"],
                     "width": 320, "height": 240, "has_audio": True},
        "scenes": [{"scene_id": "s1", "start_seconds": 0, "end_seconds": 12,
                    "evidence_ids": [ev], "description": obs("Black frame.", ev),
                    "audio_refs": [s["segment_id"] for s in tr["segments"]]}],
        "transcript": {"status": "available", "language": "en", "engine": tr["engine"],
                       "segments": [{k: s[k] for k in ("segment_id", "start_seconds",
                                                       "end_seconds", "text")}
                                    for s in tr["segments"]],
                       "music": UNKNOWN, "sound_effects": UNKNOWN},
        "creative_analysis": {k: UNKNOWN for k in ("hook", "structure", "pacing",
                                                   "format_and_style", "call_to_action")},
        "limitations": ["One frame sampled."],
    }
    result = service.validate(doc)
    assert result["valid"], result["errors"]
    doc["transcript"]["segments"][0]["text"] = "Buy my course now."
    assert "copied exactly" in str(service.validate(doc)["errors"])
    doc["transcript"]["segments"][0]["segment_id"] = "t99"
    doc["scenes"][0]["audio_refs"] = []
    assert "not a segment" in str(service.validate(doc)["errors"])
    doc["transcript"]["status"] = "no_speech_detected"
    doc["transcript"]["segments"] = []
    assert "'available'" in str(service.validate(doc)["errors"])
