"""Finding the command-line tools this server runs (ffmpeg, ffprobe, whisper-cli).

MCP clients such as Claude Desktop start servers with a minimal PATH that usually lacks
Homebrew's folders, so those are searched too.
"""

from __future__ import annotations

import os
import shutil
from functools import lru_cache

EXTRA_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")


@lru_cache(maxsize=None)
def find(name: str) -> str | None:
    if os.path.isabs(name):
        return name if os.access(name, os.X_OK) else None
    found = shutil.which(name)
    if found:
        return found
    for folder in EXTRA_DIRS:
        path = os.path.join(folder, name)
        if os.access(path, os.X_OK):
            return path
    return None


def require(name: str) -> str:
    from .media import MediaError
    path = find(name)
    if not path:
        mac = {"ffmpeg": "brew install ffmpeg", "ffprobe": "brew install ffmpeg",
               "whisper-cli": "brew install whisper-cpp"}
        win = {"ffmpeg": "winget install Gyan.FFmpeg", "ffprobe": "winget install Gyan.FFmpeg",
               "whisper-cli": "download whisper.cpp for Windows and set YCI_WHISPER_CLI"}
        hint = (win if os.name == "nt" else mac).get(name, "")
        raise MediaError("missing_tool", f"{name} was not found on this computer."
                         + (f" Install it with: {hint}" if hint else ""))
    return path
