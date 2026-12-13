"""Decode every presentation frame. Measurements are not semantic descriptions."""
import array
import asyncio
import hashlib
import json
import math
import subprocess
import threading
from fractions import Fraction
from pathlib import Path

from .library import encode, slugify
from .media import now_iso
from .tools import require

WIDTH, HEIGHT = 32, 18
SAMPLES = 8000


def probe(path):
    data = subprocess.check_output([require("ffprobe"), "-v", "error", "-protocol_whitelist",
        "file", "-select_streams", "v:0", "-show_entries",
        "stream=time_base:frame=best_effort_timestamp,duration,pkt_duration", "-of", "json", path],
        timeout=180)
    info = json.loads(data)
    frames = info["frames"]
    if not frames:
        raise ValueError("No video frames decoded")
    return frames, Fraction(info["streams"][0]["time_base"])


def audio_track(path):
    return subprocess.check_output([require("ffmpeg"), "-nostdin", "-v", "error",
        "-protocol_whitelist", "file", "-i", path, "-map", "0:a:0", "-ac", "1",
        "-ar", str(SAMPLES), "-f", "s16le", "pipe:1"], timeout=180)


def measure(index, stamps, unit, pixels, previous, audio, scene):
    stamp = stamps[index]
    tick = int(stamp.get("best_effort_timestamp", 0))
    if len(stamps) > 1 and "best_effort_timestamp" not in stamp:
        raise ValueError("Missing presentation timestamp")
    start = tick - int(stamps[0].get("best_effort_timestamp", 0))
    duration = (int(stamps[index+1]["best_effort_timestamp"]) - tick if index+1 < len(stamps)
                else int(stamp.get("duration", stamp.get("pkt_duration", 0))))
    ms = float(start * unit * 1000)
    length = float(duration * unit * 1000)
    n = WIDTH * HEIGHT
    rgb = [round(sum(pixels[c::3])/n) for c in range(3)]
    diff = round(sum(abs(a-b) for a,b in zip(previous, pixels))/len(pixels), 2) if previous else None
    cut = diff is not None and diff >= 42
    scene += int(cut)
    level = None
    if audio is not None:
        samples = array.array("h", audio[max(0,round(ms*8))*2:max(0,round((ms+length)*8))*2])
        if samples:
            rms = math.sqrt(sum(x*x for x in samples)/len(samples))
            level = round(20*math.log10(max(1, rms)/32768), 1)
    return dict(index=index, pts=tick, time_base=str(unit), pts_ms=round(ms,4),
                duration_ms=round(length,4) if length else None, scene=f"s{scene}",
                mean_rgb=rgb, brightness=round(sum(a*b for a,b in zip(rgb,(.299,.587,.114))),1),
                mean_pixel_change=diff, possible_cut=cut, audio_rms_dbfs=level,
                visual=None, ocr=None, review_status="unreviewed"), scene


def scan(lib, name, post_id, record, progress, stop):
    path = record["path"]
    slug = slugify(name)
    version = hashlib.sha256((post_id + record["sha256"] + "v1").encode()).hexdigest()
    def update(values):
        def edit(doc):
            item = lib.item(doc, post_id)
            analysis = item["analysis"]
            if analysis.get("version") != version:
                if values.get("status") != "decoding":
                    raise ValueError("Analysis superseded")
                if analysis.get("version"):
                    item.setdefault("prior_analyses", []).append(analysis)
                item["analysis"] = analysis = dict(version=version, media_id=record["media_id"],
                    sha256=record["sha256"], metadata=record["metadata"], reviews=[],
                    frames_described=0, performance_verdict="insufficient_evidence")
            analysis.update(values)
        return lib.change(name, edit)

    update(dict(status="decoding", started_at=now_iso(), error=None))
    try:
        with Path(path).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                raise ValueError("File fingerprint changed. Reimport the media.")
        stamps, unit = probe(path)
        audio = audio_track(path) if record["metadata"].get("has_audio") else None
        with lib.db() as con:
            resume = con.execute("SELECT count(*) FROM frames WHERE slug=? AND version=?",
                                 (slug, version)).fetchone()[0]
        args = [require("ffmpeg"), "-v", "error", "-xerror", "-nostdin", "-protocol_whitelist",
                "file", "-i", path, "-map", "0:v:0", "-vf", f"scale={WIDTH}:{HEIGHT}:flags=area",
                "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        previous = None
        scene = 1
        batch = []
        cues = []
        previous_level = None
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                for idx, stamp in enumerate(stamps):
                    if stop.is_set():
                        raise InterruptedError("Cancelled")
                    pixels = proc.stdout.read(WIDTH*HEIGHT*3)
                    if len(pixels) != WIDTH*HEIGHT*3:
                        raise ValueError(f"Unexpected end at frame {idx}")
                    frame, scene = measure(idx, stamps, unit, pixels, previous, audio, scene)
                    previous = pixels
                    level = frame["audio_rms_dbfs"]
                    if frame["pts_ms"] < 3000:
                        if idx == 0 or frame["possible_cut"]:
                            cues.append(dict(type="visual", frame=idx, cue="opening" if not idx else "possible cut"))
                        if level is not None and level > -35 and (previous_level is None or level-previous_level>10):
                            cues.append(dict(type="sound", frame=idx, cue="audio onset or level rise"))
                    previous_level = level
                    if idx >= resume:
                        batch.append((slug, version, idx, encode(frame)))
                    if len(batch) >= 240 or idx+1 == len(stamps):
                        with lib.db() as con:
                            con.executemany("INSERT OR IGNORE INTO frames VALUES(?,?,?,?)", batch)
                        batch.clear()
                        progress(int(98*(idx+1)/len(stamps)))
                if proc.stdout.read(1) or proc.wait(timeout=20):
                    raise ValueError("Decoded frame count or exit status mismatch")
            finally:
                if proc.poll() is None:
                    proc.kill()
        with Path(path).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                raise ValueError("Media changed during analysis. Reimport it.")
        with lib.db() as con:
            reviewed = con.execute("SELECT count(*) FROM frames WHERE slug=? AND version=? AND json_extract(data,'$.review_status')='reviewed'", (slug, version)).fetchone()[0]
        result = update(dict(status="measured", frames_described=reviewed, frames_decoded=len(stamps), total_frames=len(stamps),
            audio="measured" if audio is not None else "absent", possible_scenes=scene,
            opening_candidates=cues, finished_at=now_iso()))
        return result | dict(post_id=post_id, frames_decoded=len(stamps), version=version,
                             opening_candidates=cues)
    except Exception as exc:
        with lib.db() as con:
            count = con.execute("SELECT count(*) FROM frames WHERE slug=? AND version=?", (slug,version)).fetchone()[0]
        update(dict(status="partial", frames_decoded=count, error=str(exc)))
        raise


async def run_scan(lib, name, post_id, record, progress):
    stop = threading.Event()
    try:
        return await asyncio.to_thread(scan, lib, name, post_id, record, progress, stop)
    finally:
        stop.set()
