"""Background jobs for slow work (PRD §7: progress via job polling).

Jobs run as tasks in the server's event loop. One heavy job runs at a time, so a laptop
is not asked to transcribe several videos at once; others wait in order.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Awaitable, Callable

from .media import MediaError, now_iso

MAX_WAIT_SECONDS = 50
KEEP_FINISHED = 200


class Jobs:
    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self._heavy = asyncio.Semaphore(1)

    def view(self, job: dict) -> dict:
        out = {k: job[k] for k in ("job_id", "kind", "media_id", "status", "progress",
                                   "created_at")}
        if job["status"] == "done":
            out["result"] = job["result"]
        elif job["status"] == "failed":
            out["error"] = job["error"]
        else:
            out["note"] = "Still working. Call get_job with this job_id to wait for it."
        return out

    def find_active(self, kind: str, media_id: str) -> dict | None:
        for job in self.jobs.values():
            if job["kind"] == kind and job["media_id"] == media_id and \
                    job["status"] in ("queued", "running"):
                return job
        return None

    def start(self, kind: str, media_id: str,
              work: Callable[[Callable[[int], None]], Awaitable[dict]]) -> dict:
        existing = self.find_active(kind, media_id)
        if existing:
            return existing
        job = {"job_id": f"job_{uuid.uuid4().hex[:12]}", "kind": kind, "media_id": media_id,
               "status": "queued", "progress": 0, "created_at": now_iso(),
               "result": None, "error": None, "finished": None}
        self.jobs[job["job_id"]] = job

        def progress(pct: int) -> None:
            job["progress"] = max(job["progress"], int(pct))

        async def run():
            async with self._heavy:
                job["status"] = "running"
                try:
                    job["result"] = await work(progress)
                    job["status"], job["progress"] = "done", 100
                except MediaError as exc:
                    job["status"], job["error"] = "failed", {"code": exc.code,
                                                             "message": exc.message}
                except Exception as exc:  # report, never crash the server
                    job["status"], job["error"] = "failed", {
                        "code": "internal_error", "message": f"{type(exc).__name__}: {exc}"}
                finally:
                    job["finished"] = time.time()
                    self._trim()

        self.tasks[job["job_id"]] = asyncio.get_running_loop().create_task(run())
        return job

    def _trim(self) -> None:
        done = [j for j in self.jobs.values() if j["finished"]]
        for job in sorted(done, key=lambda j: j["finished"])[:-KEEP_FINISHED]:
            self.jobs.pop(job["job_id"], None)
            self.tasks.pop(job["job_id"], None)

    async def wait(self, job_id: str, seconds: float) -> dict:
        job = self.jobs.get(job_id)
        if not job:
            raise MediaError("unknown_job", "No job has that ID (jobs are forgotten when the "
                                            "server restarts).")
        task = self.tasks.get(job_id)
        seconds = max(0.0, min(float(seconds), MAX_WAIT_SECONDS))
        if task and not task.done() and seconds:
            try:
                await asyncio.wait_for(asyncio.shield(task), seconds)
            except asyncio.TimeoutError:
                pass
        return self.view(job)

    async def cancel_all(self) -> None:
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
