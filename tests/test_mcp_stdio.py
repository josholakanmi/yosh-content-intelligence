"""Start the real server the way Claude Code starts it (stdio) and use it as a client."""

import json
import os
import sys
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


def run(coro):
    return anyio.run(coro)


def test_stdio_end_to_end(media_dir, tmp_path, outside_dir):
    env = {**os.environ, "YCI_MEDIA_ROOTS": str(media_dir),
           "YCI_OUTPUT_ROOT": str(tmp_path / "exports"), "YCI_WORK_ROOT": str(tmp_path / "w"),
           "YCI_BRIDGE_PORT": "0"}
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "yci_mcp.py")],
                                   env=env, cwd=str(ROOT))

    async def go():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            init = await s.initialize()
            assert "untrusted" in init.instructions
            names = {t.name for t in (await s.list_tools()).tools}
            assert {"import_media", "get_image", "get_video_frame", "validate_description",
                    "export_description", "list_observations", "compare_posts"} <= names
            res = await s.call_tool("get_description_schema", {"kind": "prompt_pack"})
            assert res.structuredContent["$id"].endswith("prompt-pack-1.0.json")
            res = await s.call_tool("compare_posts", {"observation_ids": ["obs_a", "obs_b"]})
            assert res.isError and "unknown_observation" in res.content[0].text

            res = await s.call_tool("import_media", {"path": str(outside_dir / "secret.png")})
            assert res.isError and "outside_approved_roots" in res.content[0].text
            res = await s.call_tool("import_media", {"path": str(media_dir / "fake.mp4")})
            assert res.isError and "type_mismatch" in res.content[0].text

            res = await s.call_tool("import_media", {"path": str(media_dir / "photo.jpg")})
            assert not res.isError
            rec = res.structuredContent
            res = await s.call_tool("get_image", {"media_id": rec["media_id"]})
            kinds = [c.type for c in res.content]
            assert kinds == ["image", "text"]
            assert res.content[0].mimeType == "image/jpeg" and len(res.content[0].data) > 100
            ev = json.loads(res.content[1].text)["evidence_id"]

            from test_descriptions import image_doc
            doc = image_doc(rec, ev)
            res = await s.call_tool("validate_description", {"document": doc})
            assert res.structuredContent["valid"], res.structuredContent
            res = await s.call_tool("export_description", {"document": doc, "name": "smoke"})
            out = res.structuredContent
            assert out["exported"] and Path(out["path"]).is_file()

            vid = (await s.call_tool("import_media",
                                     {"path": str(media_dir / "clip.mp4")})).structuredContent
            res = await s.call_tool("get_video_frame", {"media_id": vid["media_id"],
                                                        "seconds": 2})
            assert res.content[0].type == "image"
            res = await s.call_tool("get_video_frame", {"media_id": vid["media_id"],
                                                        "seconds": 99})
            assert res.isError and "bad_timestamp" in res.content[0].text

            # Scenes, then one frame per scene, through MCP.
            res = await s.call_tool("detect_scenes", {"media_id": vid["media_id"]})
            assert res.structuredContent["status"] == "done"
            assert res.structuredContent["result"]["scene_count"] >= 1
            res = await s.call_tool("get_video_frames", {"media_id": vid["media_id"],
                                                         "per_scene": True})
            assert not res.isError
            images = [c for c in res.content if c.type == "image"]
            index = json.loads(res.content[0].text)
            assert len(images) == index["frame_count"] >= 1
            res = await s.call_tool("get_video_frames", {"media_id": vid["media_id"],
                                                         "every_seconds": 1})
            assert len([c for c in res.content if c.type == "image"]) == 6

            # Transcription through MCP. The fixture's audio is a steady tone: no speech.
            from yci.config import Settings
            if Settings().whisper_model.is_file():
                res = await s.call_tool("transcribe_media", {"media_id": vid["media_id"],
                                                             "wait_seconds": 50})
                job = res.structuredContent
                if job["status"] != "done":
                    job = (await s.call_tool("get_job", {"job_id": job["job_id"],
                                                         "wait_seconds": 50})).structuredContent
                assert job["status"] == "done", job
                assert job["result"]["status"] == "no_speech_detected"

    run(go)


def test_stdio_inspect_selected_tab(tmp_path):
    """The MCP server hosts the bridge; a fake extension answers; the tool returns fields."""
    from test_bridge import FakeExtension, free_port
    from yci.bridge import load_token

    port = free_port()
    work = tmp_path / "w"
    env = {**os.environ, "YCI_WORK_ROOT": str(work), "YCI_OUTPUT_ROOT": str(tmp_path / "o"),
           "YCI_MEDIA_ROOTS": str(tmp_path), "YCI_BRIDGE_PORT": str(port)}
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "yci_mcp.py")],
                                   env=env, cwd=str(ROOT))
    url = "https://www.tiktok.com/@dancer/video/7400000000000000001"

    async def go():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool("inspect_selected_tab", {})
            assert res.isError and "extension_not_connected" in res.content[0].text

            ext = FakeExtension(port)
            assert "101" in await ext.open()
            await ext.send({"type": "hello", "token": load_token(work), "version": "1.0.0",
                            "selection": {"url": url, "title": "post"}})
            assert (await ext.recv())["type"] == "welcome"

            async def answer():
                req = await ext.recv()
                await ext.send({"type": "result", "id": req["id"], "ok": True, "capture": {
                    "url": url, "title": "post", "visible": [], "meta": {},
                    "platform": {"e2e": {"like-count": ["1.2K"], "comment-count": ["34"]}}}})
            async with anyio.create_task_group() as tg:
                tg.start_soon(answer)
                res = await s.call_tool("inspect_selected_tab", {})
            out = res.structuredContent
            assert not res.isError and out["platform"] == "tiktok"
            assert out["metrics"]["likes"]["value"] == 1200
            assert out["metrics"]["views"]["value"] is None
            assert out["elapsed_seconds"] < 10
            status = (await s.call_tool("get_bridge_status", {})).structuredContent
            assert status["bridge"] == "host" and status["extension_connected"] is True

    run(go)
