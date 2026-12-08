"""What the MCP tools do, free of MCP so it can be tested directly.

Evidence: every picture the server shows the assistant gets an evidence ID, recorded in
instance/evidence.json. A description may cite only evidence IDs issued for its own asset,
so a draft cannot claim to rest on pictures the assistant never saw.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from pydantic import ValidationError

from .config import Settings
from .media import MediaError, MediaRegistry, atomic_write_json, now_iso, render_for_host
from .schemas import MODELS, SCHEMA_VERSION, json_schema


class Service:
    def __init__(self, settings: Settings):
        self.settings = settings.prepared()
        self.media = MediaRegistry(self.settings)
        self._evidence_path = self.settings.work_root / "evidence.json"
        self._lock = threading.Lock()
        try:
            self._evidence: dict[str, dict] = json.loads(self._evidence_path.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self._evidence = {}
        self.cleanup_temp()

    # --- housekeeping ---------------------------------------------------------------

    def cleanup_temp(self) -> int:
        """Delete temporary files older than the retention period. Exports are kept."""
        tmp = self.settings.work_root / "tmp"
        if not tmp.is_dir():
            return 0
        cutoff = time.time() - self.settings.temp_retention_hours * 3600
        removed = 0
        for path in sorted(tmp.rglob("*"), reverse=True):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
                elif path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
            except OSError:
                pass
        return removed

    def info(self) -> dict:
        s = self.settings
        return {
            "schema_version": SCHEMA_VERSION,
            "approved_media_folders": [str(r) for r in s.media_roots],
            "export_folder": str(s.output_root),
            "limits": {
                "max_media_mb": s.max_media_bytes // 1048576,
                "max_video_seconds": s.max_video_seconds,
                "max_frames_per_batch": s.max_frames_per_batch,
                "max_comments": s.max_comments,
                "temporary_files_kept_hours": s.temp_retention_hours,
                "image_long_edge_sent_to_assistant": s.host_image_max_edge,
            },
            "supported_files": ["mp4", "m4v", "mov", "webm", "jpeg", "png", "webp"],
            "privacy": ("Files stay on this computer. Pictures and text that tools return go "
                        "to the assistant, which may process them in the cloud."),
        }

    # --- evidence -------------------------------------------------------------------

    def _issue(self, evidence_id: str, media_id: str, **details) -> None:
        with self._lock:
            if evidence_id not in self._evidence:
                self._evidence[evidence_id] = {"media_id": media_id, "issued_at": now_iso(),
                                               **details}
                atomic_write_json(self._evidence_path, self._evidence)

    def image_evidence(self, media_id: str) -> tuple[bytes, dict]:
        record = self.media.get(media_id)
        if record["kind"] != "image":
            raise MediaError("wrong_kind", "That media is a video; use get_video_frame.")
        jpeg = render_for_host(Path(record["path"]), self.settings.host_image_max_edge)
        evidence_id = f"ev_{media_id}_image"
        self._issue(evidence_id, media_id, type="image")
        meta = record["metadata"]
        return jpeg, {"evidence_id": evidence_id, "media_id": media_id,
                      "original_size": [meta["width"], meta["height"]],
                      "sent_bytes": len(jpeg)}

    def frame_evidence(self, media_id: str, seconds: float,
                       max_edge: int | None = None) -> tuple[bytes, dict]:
        record = self.media.get(media_id)
        if record["kind"] != "video":
            raise MediaError("wrong_kind", "That media is an image; use get_image.")
        duration = record["metadata"]["duration_seconds"]
        if not 0 <= seconds < duration:
            raise MediaError("bad_timestamp", f"Choose a time from 0 to below {duration} s.")
        ms = int(round(seconds * 1000))
        jpeg = render_for_host(Path(record["path"]),
                               max_edge or self.settings.host_image_max_edge,
                               seek_seconds=ms / 1000)
        evidence_id = f"ev_{media_id}_f{ms:08d}"
        self._issue(evidence_id, media_id, type="frame", seconds=ms / 1000)
        return jpeg, {"evidence_id": evidence_id, "media_id": media_id,
                      "timestamp_seconds": ms / 1000, "sent_bytes": len(jpeg)}

    # --- descriptions ---------------------------------------------------------------

    def schema(self, kind: str) -> dict:
        if kind not in MODELS:
            raise MediaError("unknown_kind", "kind must be 'video', 'image' or 'prompt_pack'.")
        return json_schema(kind)

    def validate(self, document: dict) -> dict:
        """Check a draft. Returns {valid, errors, kind}; never raises for a bad draft."""
        if not isinstance(document, dict):
            return {"valid": False, "errors": [{"path": "", "message": "must be a JSON object"}]}
        kind = document.get("kind")
        if kind not in MODELS:
            return {"valid": False, "errors": [
                {"path": "kind", "message": "must be 'video', 'image' or 'prompt_pack'"}]}
        try:
            model = MODELS[kind].model_validate(document)
        except ValidationError as exc:
            errors = [{"path": ".".join(str(p) for p in e["loc"]), "message": e["msg"]}
                      for e in exc.errors(include_url=False)[:50]]
            return {"valid": False, "kind": kind, "errors": errors}
        errors = (self._check_prompt_pack(model) if kind == "prompt_pack"
                  else self._check_against_media(model))
        return {"valid": not errors, "kind": kind, "errors": errors,
                "model": model if not errors else None}

    def _check_against_media(self, model) -> list[dict]:
        errors: list[dict] = []
        try:
            record = self.media.get(model.asset_id)
        except MediaError as exc:
            return [{"path": "asset_id", "message": exc.message}]
        if record["kind"] != model.kind:
            errors.append({"path": "kind", "message": f"asset {model.asset_id} is a "
                                                      f"{record['kind']}"})
        src = model.source
        if src.type == "local_file":
            if src.media_id not in (None, model.asset_id):
                errors.append({"path": "source.media_id", "message": "must equal asset_id"})
            if src.sha256 not in (None, record["sha256"]):
                errors.append({"path": "source.sha256", "message": "does not match the file"})
        meta = record["metadata"]
        if model.kind == "image":
            dims = (model.dimensions.width, model.dimensions.height)
            if dims != (meta["width"], meta["height"]):
                errors.append({"path": "dimensions", "message":
                               f"the image is {meta['width']}x{meta['height']}"})
        else:
            m = model.metadata
            if (m.width, m.height) != (meta["width"], meta["height"]):
                errors.append({"path": "metadata", "message":
                               f"the video is {meta['width']}x{meta['height']}"})
            if abs(m.duration_seconds - meta["duration_seconds"]) > 0.5:
                errors.append({"path": "metadata.duration_seconds", "message":
                               f"the video is {meta['duration_seconds']} s long"})
            if m.has_audio != meta["has_audio"]:
                errors.append({"path": "metadata.has_audio", "message":
                               f"has_audio is {meta['has_audio']} for this file"})
            if not meta["has_audio"] and model.transcript.status not in (
                    "no_audio_track", "not_run", "unavailable"):
                errors.append({"path": "transcript.status", "message":
                               "the file has no audio track: use 'no_audio_track'"})
        for path, eid in _evidence_refs(model.model_dump(mode="python")):
            ev = self._evidence.get(eid)
            if ev is None:
                errors.append({"path": path, "message": f"{eid} was never issued: cite only "
                                                        "IDs returned by get_image or "
                                                        "get_video_frame"})
            elif ev["media_id"] != model.asset_id:
                errors.append({"path": path, "message": f"{eid} belongs to another asset"})
        if model.kind == "video":
            errors += self._check_transcript(model)
            for i, scene in enumerate(model.scenes):
                for eid in scene.evidence_ids:
                    ev = self._evidence.get(eid)
                    if ev and ev.get("type") == "frame" and not (
                            scene.start_seconds - 0.05 <= ev["seconds"] <= scene.end_seconds + 0.05):
                        errors.append({"path": f"scenes.{i}.evidence_ids", "message":
                                       f"{eid} is at {ev['seconds']} s, outside this scene"})
        return errors[:50]

    def _check_transcript(self, model) -> list[dict]:
        """A description's transcript must be the one this server produced for the file."""
        from .transcribe import cached
        tr = model.transcript
        if tr.status not in ("available", "no_speech_detected"):
            return []
        made = cached(self.settings, model.asset_id)
        if not made:
            return [{"path": "transcript.status", "message":
                     "no transcript was produced for this file (or it has expired): run "
                     "transcribe_media, or use status 'not_run'"}]
        if made["status"] != tr.status:
            return [{"path": "transcript.status", "message":
                     f"the transcription result for this file is '{made['status']}'"}]
        known = {seg["segment_id"]: seg for seg in made["segments"]}
        errors = []
        for i, seg in enumerate(tr.segments):
            ref = known.get(seg.segment_id)
            norm = lambda t: " ".join(t.split())
            if not ref:
                errors.append({"path": f"transcript.segments.{i}", "message":
                               f"{seg.segment_id} is not a segment of this file's transcript"})
            elif norm(ref["text"]) != norm(seg.text) or \
                    abs(ref["start_seconds"] - seg.start_seconds) > 0.05 or \
                    abs(ref["end_seconds"] - seg.end_seconds) > 0.05:
                errors.append({"path": f"transcript.segments.{i}", "message":
                               f"{seg.segment_id} must be copied exactly from the transcript "
                               "(text and times)"})
        return errors

    def _check_prompt_pack(self, model) -> list[dict]:
        """References must be imported files, and every cited evidence ID must come from one
        of them (a reference's own evidence from that reference). Speech from the references'
        transcripts must not be copied into the prompts."""
        from .transcribe import cached
        errors: list[dict] = []
        assets: set[str] = set()
        for i, ref in enumerate(model.references):
            try:
                self.media.get(ref.asset_id)
            except MediaError as exc:
                errors.append({"path": f"references.{i}.asset_id", "message": exc.message})
                continue
            assets.add(ref.asset_id)
            for eid in ref.evidence_ids:
                ev = self._evidence.get(eid)
                if ev and ev["media_id"] != ref.asset_id:
                    errors.append({"path": f"references.{i}.evidence_ids", "message":
                                   f"{eid} belongs to another asset, not {ref.asset_id}"})
        for path, eid in _evidence_refs(model.model_dump(mode="python")):
            ev = self._evidence.get(eid)
            if ev is None:
                errors.append({"path": path, "message": f"{eid} was never issued: cite only "
                                                        "IDs returned by get_image, "
                                                        "get_video_frame or get_video_frames"})
            elif ev["media_id"] not in assets:
                errors.append({"path": path, "message": f"{eid} is not from a listed "
                                                        "reference"})
        spoken = []
        for asset in assets:
            made = cached(self.settings, asset)
            for seg in (made or {}).get("segments", []):
                spoken.append(_words(seg["text"]))
        if spoken:
            texts = [(f"shots.{i}.video_prompt", s.video_prompt)
                     for i, s in enumerate(model.shots)] + \
                    [(f"shots.{i}.frames.{j}.text", f.text)
                     for i, s in enumerate(model.shots) for j, f in enumerate(s.frames)] + \
                    [(f"creative_suggestions.{i}", t)
                     for i, t in enumerate(model.creative_suggestions)]
            for path, text in texts:
                hit = _shared_run(_words(text), spoken, 8)
                if hit:
                    errors.append({"path": path, "message": "copies speech from a reference "
                                   f"(\"{hit}\"); write original words"})
        return errors[:50]

    def load_description(self, name: str) -> dict:
        """An exported video description, by file name, from the export folder's video/."""
        folder = (self.settings.output_root / "video").resolve()
        stem = Path(name).name
        path = (folder / (stem if stem.endswith(".json") else f"{stem}.json")).resolve()
        if path.parent != folder or not path.is_file():
            raise MediaError("unknown_description", f"No exported video description named "
                                                    f"{stem!r} in {folder}.")
        try:
            data = MODELS["video"].model_validate(json.loads(path.read_text("utf-8")))
        except (json.JSONDecodeError, ValidationError):
            raise MediaError("invalid_description", f"{stem} is not a valid video description.")
        return data.model_dump(mode="json") | {"_file": path.name}

    def save_json(self, folder_name: str, data: dict, name: str) -> dict:
        folder = self.settings.output_root / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        slug = _slug(name)
        dest = folder / f"{slug}.json"
        n = 2
        while dest.exists():
            dest = folder / f"{slug}-{n}.json"
            n += 1
        atomic_write_json(dest, data)
        real = dest.resolve()
        if not real.is_relative_to(self.settings.output_root):  # belt and braces
            real.unlink(missing_ok=True)
            raise MediaError("invalid_path", "Export path left the export folder.")
        return {"exported": True, "path": str(real), "bytes": real.stat().st_size}

    def export(self, document: dict, name: str | None = None) -> dict:
        result = self.validate(document)
        if not result["valid"]:
            return {"exported": False, "errors": result["errors"]}
        model = result["model"]
        default = model.title if model.kind == "prompt_pack" else model.asset_id
        return self.save_json(model.kind, model.model_dump(mode="json"), name or default)


def _slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-_")[:80]
    return slug or "description"


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _shared_run(words: list[str], sources: list[list[str]], n: int) -> str | None:
    """The first run of n words that also appears in one of sources, if any."""
    grams = {tuple(src[i:i + n]) for src in sources for i in range(len(src) - n + 1)}
    for i in range(len(words) - n + 1):
        if tuple(words[i:i + n]) in grams:
            return " ".join(words[i:i + n])
    return None


def _evidence_refs(data, path: str = ""):
    """Every (path, evidence ID) in a dumped description."""
    if isinstance(data, dict):
        for key, value in data.items():
            sub = f"{path}.{key}" if path else key
            if key in ("evidence_ids", "based_on_evidence_ids"):
                for eid in value or []:
                    yield sub, eid
            else:
                yield from _evidence_refs(value, sub)
    elif isinstance(data, list):
        for i, value in enumerate(data):
            yield from _evidence_refs(value, f"{path}.{i}")
