"""Scene boundaries and frame batches (PRD R05).

Scene cuts come from FFmpeg's scene-change score: each frame is compared with the one
before it, and a score above the threshold counts as a cut. That finds hard cuts
reliably; gradual fades and dissolves can be missed, and flashes or fast motion can add
cuts that are not edits. Results say so.

Frame batches: up to max_frames_per_batch frames per request, at given times, at a fixed
interval, or one from the middle of each detected scene. Each frame gets an evidence ID.
"""

from __future__ import annotations

import json
import re
import time

from .config import Settings
from .media import MediaError, atomic_write_json, now_iso
from .tools import require
from .transcribe import _run

SCENE_NOTE = ("Cuts are found by comparing each frame with the previous one. Hard cuts are "
              "found reliably; gradual fades or dissolves can be missed, and flashes or fast "
              "motion can show up as extra cuts. Treat boundaries as evidence to check "
              "against frames, not as certain edits.")
MIN_SCENE_SECONDS = 0.4
MAX_SCENES = 500
_PTS = re.compile(rb"pts_time:([0-9.]+)")
_SCORE = re.compile(rb"lavfi\.scene_score=([0-9.]+)")
_OUT = re.compile(rb"out_time_us=(\d+)")


def scenes_path(settings: Settings, media_id: str, threshold: float):
    return settings.work_root / "tmp" / "scenes" / f"{media_id}-{threshold:.2f}.json"


def cached_scenes(settings: Settings, media_id: str, threshold: float) -> dict | None:
    try:
        return json.loads(scenes_path(settings, media_id, threshold).read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def latest_scenes(settings: Settings, media_id: str) -> dict | None:
    folder = settings.work_root / "tmp" / "scenes"
    files = sorted(folder.glob(f"{media_id}-*.json"), key=lambda p: p.stat().st_mtime)
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text("utf-8"))
    except json.JSONDecodeError:
        return None


async def detect_scenes(record: dict, settings: Settings, threshold: float = 0.3,
                        progress=lambda pct: None) -> dict:
    if record["kind"] != "video":
        raise MediaError("wrong_kind", "Scenes can only be found in videos.")
    if not 0.05 <= threshold <= 0.95:
        raise MediaError("bad_threshold", "Sensitivity must be between 0.05 and 0.95.")
    media_id = record["media_id"]
    hit = cached_scenes(settings, media_id, threshold)
    if hit:
        return hit | {"from_cache": True}
    duration = float(record["metadata"]["duration_seconds"])
    started = time.monotonic()
    cuts: list[dict] = []

    def on_line(line: bytes) -> None:
        m = _PTS.search(line)
        if m:
            cuts.append({"at": float(m.group(1)), "score": None})
            return
        m = _SCORE.search(line)
        if m and cuts and cuts[-1]["score"] is None:
            cuts[-1]["score"] = round(float(m.group(1)), 3)
            return
        m = _OUT.search(line)
        if m and duration:
            progress(min(99, int(int(m.group(1)) / 1e6 / duration * 100)))

    code, tail = await _run(
        [require("ffmpeg"), "-hide_banner", "-nostdin", "-i", record["path"], "-an", "-sn",
         "-dn", "-vf", f"scale=320:-2,select='gt(scene,{threshold / 2})',"
                       "metadata=print:key=lavfi.scene_score",
         "-fps_mode", "vfr", "-f", "null", "-", "-progress", "pipe:2"],
        timeout=60 + duration * 3, on_stderr=on_line)
    if code != 0:
        raise MediaError("scene_detection_failed", "The video could not be scanned for cuts.")

    # Changes scoring between half the threshold and the threshold are not counted as cuts
    # but are listed, so a low-contrast cut (e.g. blue to purple, about 0.2) is not lost.
    possible = [{"at_seconds": round(c["at"], 3), "score": c["score"]} for c in cuts
                if c["score"] is not None and c["score"] <= threshold][:100]
    cuts = [c for c in cuts if c["score"] is None or c["score"] > threshold]
    # Cuts closer together than MIN_SCENE_SECONDS (flashes) are merged into one.
    bounds = [0.0]
    for cut in cuts:
        if MIN_SCENE_SECONDS <= cut["at"] <= duration - MIN_SCENE_SECONDS / 2 and \
                cut["at"] - bounds[-1] >= MIN_SCENE_SECONDS:
            bounds.append(round(cut["at"], 3))
    bounds = bounds[:MAX_SCENES]
    scores = {round(c["at"], 3): c["score"] for c in cuts}
    scenes = []
    for i, start in enumerate(bounds):
        end = bounds[i + 1] if i + 1 < len(bounds) else duration
        scenes.append({"scene_id": f"s{i + 1}", "start_seconds": start,
                       "end_seconds": round(end, 3),
                       "cut_score": scores.get(start) if i else None})
    result = {"media_id": media_id, "threshold": threshold, "duration_seconds": duration,
              "scene_count": len(scenes), "scenes": scenes,
              "possible_cuts": possible,
              "possible_cuts_note": ("Smaller changes below the sensitivity, not counted as "
                                     "cuts: check frames either side before treating any "
                                     "as an edit."),
              "note": SCENE_NOTE,
              "created_at": now_iso(), "elapsed_seconds": round(time.monotonic() - started, 2)}
    if len(cuts) > MAX_SCENES:
        result["note"] += f" Only the first {MAX_SCENES} scenes are listed."
    atomic_write_json(scenes_path(settings, media_id, threshold), result)
    return result


def plan_frames(record: dict, settings: Settings, *, timestamps: list[float] | None,
                every_seconds: float | None, per_scene: bool, start_scene: int,
                start_seconds: float) -> tuple[list[dict], dict]:
    """The frames to take: [{seconds, scene_id?}], plus paging information."""
    duration = float(record["metadata"]["duration_seconds"])
    limit = settings.max_frames_per_batch
    chosen = sum(x is not None and x is not False for x in (timestamps, every_seconds,
                                                            per_scene or None))
    if chosen != 1:
        raise MediaError("bad_request", "Give exactly one of: timestamps, every_seconds, or "
                                        "per_scene=true.")
    last = max(0.0, duration - 0.05)
    page: dict = {}
    if timestamps is not None:
        if not timestamps or len(timestamps) > limit:
            raise MediaError("too_many_frames", f"Give 1 to {limit} timestamps per request.")
        bad = [t for t in timestamps if not 0 <= t < duration]
        if bad:
            raise MediaError("bad_timestamp", f"Times must be from 0 to below {duration} s.")
        plan = [{"seconds": float(t)} for t in timestamps]
    elif every_seconds is not None:
        if every_seconds < 0.2:
            raise MediaError("bad_request", "every_seconds must be at least 0.2.")
        times, t = [], max(0.0, start_seconds)
        while t < duration and len(times) < limit:
            times.append(round(t, 3))
            t += every_seconds
        if not times:
            raise MediaError("bad_timestamp", "start_seconds is after the end of the video.")
        plan = [{"seconds": min(x, last)} for x in times]
        if t < duration:
            page = {"next_start_seconds": round(t, 3),
                    "note": f"Limit of {limit} frames reached; ask again from "
                            f"next_start_seconds for the rest."}
    else:
        scenes = latest_scenes(settings, record["media_id"])
        if not scenes:
            raise MediaError("no_scenes", "Run detect_scenes for this video first.")
        todo = scenes["scenes"][max(0, start_scene - 1):]
        batch = todo[:limit]
        if not batch:
            raise MediaError("bad_request", "start_scene is past the last scene.")
        plan = [{"seconds": min(round((s["start_seconds"] + s["end_seconds"]) / 2, 3), last),
                 "scene_id": s["scene_id"]} for s in batch]
        if len(todo) > limit:
            page = {"next_start_scene": start_scene + limit,
                    "note": f"Limit of {limit} frames reached; ask again with "
                            f"start_scene={start_scene + limit} for the rest."}
    return plan, page
