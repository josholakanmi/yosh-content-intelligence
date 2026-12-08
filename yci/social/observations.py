"""Saved readings from inspect_selected_tab, so comparisons use what the server observed.

Each reading gets an observation ID. Readings are kept for the temporary-retention period
(24 hours by default); save a comparison with compare_posts(save_as=...) to keep it.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from ..media import MediaError, atomic_write_json

MAX_ENTRIES = 2000


class Observations:
    def __init__(self, work_root: Path, retention_hours: int = 24):
        self.path = work_root / "tmp" / "observations.json"
        self.max_age = retention_hours * 3600
        self._lock = threading.Lock()
        try:
            self._items: dict[str, dict] = json.loads(self.path.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self._items = {}

    def _prune(self) -> None:
        cutoff = time.time() - self.max_age
        self._items = {k: v for k, v in self._items.items() if v["saved_at"] >= cutoff}
        if len(self._items) > MAX_ENTRIES:
            keep = sorted(self._items.items(), key=lambda kv: kv[1]["saved_at"])[-MAX_ENTRIES:]
            self._items = dict(keep)

    def save(self, result: dict) -> str:
        obs_id = f"obs_{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._prune()
            self._items[obs_id] = {"saved_at": time.time(), "result": result}
            atomic_write_json(self.path, self._items)
        return obs_id

    def get(self, obs_id: str) -> dict:
        with self._lock:
            self._prune()
            entry = self._items.get(obs_id or "")
        if not entry:
            raise MediaError("unknown_observation",
                             f"No saved reading {obs_id!r} (readings are kept for 24 hours). "
                             "Inspect the post again.")
        return entry["result"] | {"observation_id": obs_id}

    def list(self) -> list[dict]:
        with self._lock:
            self._prune()
            items = sorted(self._items.items(), key=lambda kv: kv[1]["saved_at"], reverse=True)
        out = []
        for obs_id, entry in items:
            r = entry["result"]
            out.append({"observation_id": obs_id, "platform": r.get("platform"),
                        "page_type": r.get("page_type") or ("post" if r.get("is_post_page")
                                                             else "other"),
                        "url": r.get("url"), "post_id": r.get("post_id"),
                        "retrieved_at": r.get("retrieved_at")})
        return out
