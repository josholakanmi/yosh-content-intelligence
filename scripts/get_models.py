"""Download the two transcription models into models/ and check their SHA-256 checksums.

Run from the project folder (macOS or Windows):
    .venv/bin/python scripts/get_models.py          (macOS)
    .venv\\Scripts\\python scripts\\get_models.py     (Windows)

About 548 MB. Files already present with the right checksum are skipped.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

MODELS = Path(__file__).resolve().parent.parent / "models"
FILES = [
    ("ggml-large-v3-turbo-q5_0.bin",
     "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin",
     "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
    ("ggml-silero-v5.1.2.bin",
     "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin",
     "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf"),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    MODELS.mkdir(exist_ok=True)
    for name, url, expected in FILES:
        dest = MODELS / name
        if dest.exists() and sha256(dest) == expected:
            print(f"{name}: already here")
            continue
        part = dest.with_suffix(".part")
        print(f"{name}: downloading…", flush=True)
        with urllib.request.urlopen(url) as resp, part.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while block := resp.read(1 << 20):
                out.write(block)
                done += len(block)
                if total:
                    print(f"\r  {done * 100 // total}%", end="", flush=True)
        print()
        if sha256(part) != expected:
            part.unlink()
            print(f"{name}: checksum did not match; nothing kept. Try again.", file=sys.stderr)
            return 1
        part.replace(dest)
        print(f"{name}: done, checksum OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
