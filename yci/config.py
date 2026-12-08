"""Settings, read from environment variables (or a .env-style file the launcher exports).

Everything defaults to the PRD's limits (section 7). Paths are resolved once, so later
checks compare real paths and a symlink cannot smuggle a file in from elsewhere.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

MB = 1024 * 1024


def _paths(value: str | None, default: list[Path]) -> list[Path]:
    if not value:
        return default
    return [Path(p).expanduser() for p in value.split(os.pathsep) if p.strip()]


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw)
    if value <= 0:
        raise SystemExit(f"{name} must be a positive whole number, not {raw!r}.")
    return value


@dataclass(frozen=True)
class Settings:
    # Folders media may be imported from. Default: ~/Downloads, where the Downloader MCP
    # saves files, plus this project's own inbox folder.
    media_roots: list[Path] = field(default_factory=lambda: [
        Path("~/Downloads").expanduser(), PROJECT_DIR / "inbox"])
    output_root: Path = PROJECT_DIR / "exports"
    work_root: Path = PROJECT_DIR / "instance"
    max_media_bytes: int = 500 * MB
    max_video_seconds: int = 600
    max_frames_per_batch: int = 24
    max_comments: int = 100
    temp_retention_hours: int = 24
    # Longest edge of an image sent to the assistant. Larger images are scaled down.
    host_image_max_edge: int = 1568
    # Longest edge of each frame in a batch (smaller, so 24 frames stay a sensible size).
    batch_image_max_edge: int = 768
    # Loopback port of the Chrome extension bridge. 0 turns the bridge off.
    bridge_port: int = 8766
    # Local transcription (whisper.cpp). Models live in the project's models/ folder.
    whisper_cli: str = "whisper-cli"
    whisper_model: Path = PROJECT_DIR / "models" / "ggml-large-v3-turbo-q5_0.bin"
    vad_model: Path = PROJECT_DIR / "models" / "ggml-silero-v5.1.2.bin"

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        return cls(
            media_roots=_paths(os.environ.get("YCI_MEDIA_ROOTS"), d.media_roots),
            output_root=Path(os.environ.get("YCI_OUTPUT_ROOT", d.output_root)).expanduser(),
            work_root=Path(os.environ.get("YCI_WORK_ROOT", d.work_root)).expanduser(),
            max_media_bytes=_int("YCI_MAX_MEDIA_MB", d.max_media_bytes // MB) * MB,
            max_video_seconds=_int("YCI_MAX_VIDEO_SECONDS", d.max_video_seconds),
            max_frames_per_batch=_int("YCI_MAX_FRAMES_PER_BATCH", d.max_frames_per_batch),
            max_comments=_int("YCI_MAX_COMMENTS", d.max_comments),
            temp_retention_hours=_int("YCI_TEMP_RETENTION_HOURS", d.temp_retention_hours),
            host_image_max_edge=_int("YCI_HOST_IMAGE_MAX_EDGE", d.host_image_max_edge),
            batch_image_max_edge=_int("YCI_BATCH_IMAGE_MAX_EDGE", d.batch_image_max_edge),
            bridge_port=int(os.environ.get("YCI_BRIDGE_PORT", d.bridge_port)),
            whisper_cli=os.environ.get("YCI_WHISPER_CLI", d.whisper_cli),
            whisper_model=Path(os.environ.get("YCI_WHISPER_MODEL", d.whisper_model)).expanduser(),
            vad_model=Path(os.environ.get("YCI_VAD_MODEL", d.vad_model)).expanduser(),
        )

    def prepared(self) -> "Settings":
        """Create the folders this server owns and resolve every path."""
        for folder in (self.output_root, self.work_root):
            folder.mkdir(parents=True, exist_ok=True)
        roots = []
        for root in self.media_roots:
            if root == PROJECT_DIR / "inbox":
                root.mkdir(exist_ok=True)
            if root.is_dir():
                roots.append(root.resolve())
        return Settings(
            media_roots=roots,
            output_root=self.output_root.resolve(),
            work_root=self.work_root.resolve(),
            max_media_bytes=self.max_media_bytes,
            max_video_seconds=self.max_video_seconds,
            max_frames_per_batch=self.max_frames_per_batch,
            max_comments=self.max_comments,
            temp_retention_hours=self.temp_retention_hours,
            host_image_max_edge=self.host_image_max_edge,
            batch_image_max_edge=self.batch_image_max_edge,
            bridge_port=self.bridge_port,
            whisper_cli=self.whisper_cli,
            whisper_model=self.whisper_model,
            vad_model=self.vad_model,
        )
