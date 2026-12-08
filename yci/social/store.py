"""Recent view counts read from Instagram profile grids, for use in single-post readings.

A Reel's own page does not show its views to signed-out visitors, but the account's Reels
grid does. When a profile is inspected, its labelled grid view counts are kept here for
24 hours (the PRD's temporary retention). A later reading of one of those Reels that has no
views of its own takes the grid's, and says where and when they were read.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from ..media import atomic_write_json

MAX_AGE_SECONDS = 24 * 3600
MAX_ENTRIES = 5000


class GridViews:
    def __init__(self, work_root: Path, max_age: int = MAX_AGE_SECONDS):
        self.path = work_root / "instagram_grid_views.json"
        self.max_age = max_age
        self._lock = threading.Lock()
        try:
            self._items: dict[str, dict] = json.loads(self.path.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self._items = {}

    def _prune(self) -> None:
        cutoff = time.time() - self.max_age
        self._items = {k: v for k, v in self._items.items() if v.get("saved_at", 0) >= cutoff}
        if len(self._items) > MAX_ENTRIES:
            newest = sorted(self._items.items(), key=lambda kv: kv[1]["saved_at"])
            self._items = dict(newest[-MAX_ENTRIES:])

    def record(self, result: dict) -> int:
        """Keep the labelled view counts from a profile reading. Returns how many."""
        if result.get("platform") != "instagram" or result.get("page_type") != "profile":
            return 0
        n = 0
        with self._lock:
            for item in result.get("grid") or []:
                views = item.get("views") or {}
                if views.get("value") is None:
                    continue
                self._items[item["post_id"]] = {"views": views, "page_url": result.get("url"),
                                                "saved_at": time.time()}
                n += 1
            if n:
                self._prune()
                atomic_write_json(self.path, self._items)
        return n

    def fill(self, result: dict) -> bool:
        """Give an Instagram post reading without views the grid's count, if there is one."""
        if result.get("platform") != "instagram" or not result.get("is_post_page"):
            return False
        views = result.get("metrics", {}).get("views") or {}
        if views.get("value") is not None:
            return False
        with self._lock:
            self._prune()
            entry = self._items.get(result.get("post_id") or "")
        if not entry:
            return False
        result["metrics"]["views"] = entry["views"]
        result.setdefault("metric_sources", {})["views"] = {
            "page": "the account's profile grid", "page_url": entry["page_url"],
            "observed_at": entry["views"].get("observed_at"),
        }
        result["warnings"].append(
            "Views come from the account's profile grid, read at "
            f"{entry['views'].get('observed_at')}; this page does not show them.")
        return True
