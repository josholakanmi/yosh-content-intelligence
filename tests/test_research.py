import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from yci.library import Library, source
from yci.tools import require

ROOT = Path(__file__).resolve().parents[1]
LINK = "https://youtu.be/demo123?si=private"
POST = "youtube:demo123"


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = Library(self.root)

    def test_history_and_recovery(self):
        save = lambda i: self.lib.capture("Test A", str(i), [LINK], run_id=str(i))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(save, range(6)))
        save(1)
        path = self.root/"test-a.json"
        initial = path.read_bytes()
        data = json.loads(initial)
        self.assertEqual(len(data["items"]),1)
        self.assertEqual(len(data["items"][0]["observations"]),6)
        self.assertNotIn(b"private", initial)
        self.lib.capture("Other", "empty", [])
        self.assertFalse(json.loads((self.root/"other.json").read_bytes())["items"])
        with patch("yci.library.os.replace", side_effect=PermissionError("locked")):
            self.assertTrue(save(7)["sync_pending"])
        self.assertEqual(path.read_bytes(),initial)
        self.assertFalse(Library(self.root).recover()[0]["sync_pending"])
        self.assertEqual(len(json.loads(path.read_bytes())["runs"]),7)
        path.write_text("{}")
        self.assertTrue(save(8)["sync_pending"])
        self.assertEqual(path.read_text(),"{}")
        for bad in ("../dir","con","A/B","NUL","test-a"):
            with self.assertRaises(ValueError):
                self.lib.capture(bad,"",[])

    def test_platforms(self):
        for url in [LINK, "https://www.instagram.com/reel/example/",
                    "https://www.facebook.com/reel/123", "https://www.tiktok.com/@example/video/123"]:
            obs = dict(is_post_page=True, observation_id="obs1", url=url, metrics={"likes":0})
            self.lib.capture("Social","test",[],[obs])
        self.assertEqual(len(json.loads((self.root/"social.json").read_bytes())["items"]),4)
        self.assertEqual(source(LINK)["id"],source("https://www.youtube.com/shorts/demo123")["id"])

    def test_silent_vfr_and_resume(self):
        import hashlib
        import threading
        from yci.deep_frames import scan
        path = self.root/"silent.mp4"
        subprocess.run([require("ffmpeg"),"-v","error","-f","lavfi","-i",
            "color=red:size=160x120:rate=30:duration=10","-vf",
            "setpts='if(lt(N,150),N,150+(N-150)*2)'","-fps_mode","vfr",
            "-c:v","libx264",str(path)],check=True)
        rec = dict(path=str(path),media_id="fixture",metadata={"has_audio":False},
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.lib.capture("VFR","test",[LINK])
        stop = threading.Event()
        with self.assertRaises(InterruptedError):
            scan(self.lib,"VFR",POST,rec,lambda pct:stop.set(),stop)
        partial = json.loads((self.root/"vfr.json").read_bytes())["items"][0]
        self.assertEqual(len(partial["frames"]),240)
        self.assertEqual(partial["analysis"]["status"],"partial")
        scan(self.lib,"VFR",POST,rec,lambda pct:None,threading.Event())
        data = json.loads((self.root/"vfr.json").read_bytes())["items"][0]
        self.assertEqual(len(data["frames"]),300)
        self.assertEqual(data["analysis"]["audio"],"absent")
        self.assertIsNone(data["frames"][200]["audio_rms_dbfs"])
        self.assertAlmostEqual(data["frames"][200]["duration_ms"],66.667,places=2)
        self.assertAlmostEqual(data["frames"][2]["duration_ms"],33.333,places=2)
        self.assertEqual(data["frames"][100]["mean_pixel_change"],0)
        from yci.subscription import selection
        version = data["analysis"]["version"]
        counts = [len(selection(self.lib,"VFR",version,m)) for m in ("smart","deep","exhaustive")]
        self.assertTrue(2 < counts[0] < counts[1] < counts[2] == 300)

    def test_multi_batch_resume(self):
        from yci.auto_review import review
        from yci.deep_frames import scan
        import hashlib
        import threading
        path = self.root/"clip.mp4"
        subprocess.run([require("ffmpeg"),"-v","error","-f","lavfi","-i",
            "color=red:size=160x120:rate=30:duration=2","-c:v","libx264",str(path)],check=True)
        rec = dict(path=str(path),media_id="fixture",metadata={"has_audio":False},
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.lib.capture("Demo","fixture",[LINK])
        result = scan(self.lib,"Demo",POST,rec,lambda _:None,threading.Event())
        requests = []
        async def fake(prompt,images):
            start = sum(requests)
            requests.append(len(images))
            if images:
                return json.dumps(dict(summary="red",findings=[],descriptions=[
                    dict(index=i,visual="red",ocr=[],sound=None) for i in range(start,start+len(images))]))
            return json.dumps(dict(summary="red", findings=[],visual_hook="red",text_hook="none",
                sound_hook="absent",what_works="bright",what_doesnt="static",next_test="animate"))
        with patch.dict(os.environ,YCI_AUTO_REVIEW="codex_cli"),patch("yci.auto_review.execute",fake):
            for _ in range(2):
                state = asyncio.run(review(self.lib,"Demo",POST,rec,result,None,lambda _:None,"exhaustive"))
                self.assertEqual(state["automatic_review"],"complete",state)
                self.assertEqual(state["frames_described"],60)
        self.assertEqual(requests,[24,24,12,0])

    def test_selected_tab(self):
        from yci.server import build_server, Service, Settings
        class Bridge:
            async def inspect(self):
                return dict(url="https://www.youtube.com/watch?v=abcdefghijk",platform={})
        async def run():
            service = Service(Settings(work_root=self.root/"w",output_root=self.root/"o"))
            server = build_server(service, Bridge())
            await server.call_tool("set_research_niche", {"niche":"Channel research"})
            await server.call_tool("inspect_selected_tab", {})
            result = json.loads((self.root/"channel-research.json").read_bytes())
            self.assertEqual(result["items"][0]["id"],"youtube:abcdefghijk")
            await server.call_tool("set_research_niche", {})
            await server.call_tool("inspect_selected_tab", {})
            self.assertEqual(json.loads((self.root/"channel-research.json").read_bytes()),result)
        with patch.dict(os.environ,YCI_RESEARCH_ROOT=str(self.root)):
            asyncio.run(run())

    def test_stdio(self):
        asyncio.run(self.workflow())

    def test_bad_model_evidence(self):
        from unittest.mock import AsyncMock
        from yci.auto_review import Batch, Blocked, checked, route
        with patch.dict(os.environ, YCI_AUTO_REVIEW="auto", OPENAI_API_KEY=""):
            self.assertEqual(route(None),"codex_cli")
        bad = dict(summary="bad",descriptions=[dict(index=0,visual="a",ocr=[],sound=None)],
                   findings=[dict(kind="text_hook",first_frame=0,last_frame=33,finding="unsupported")])
        with patch("yci.auto_review.execute", AsyncMock(return_value=json.dumps(bad))) as mock:
            with self.assertRaises(Blocked):
                asyncio.run(checked("test",Batch,0,0))
            self.assertEqual(mock.await_count,2)

    def test_subscription_only(self):
        from yci.subscription import verify, environment, Blocked
        from yci.auto_review import route
        with patch.dict(os.environ, YCI_AUTO_REVIEW="api",OPENAI_API_KEY="fake",CODEX_API_KEY="fake"):
            self.assertEqual(route(),"codex_cli")
            self.assertNotIn("OPENAI_API_KEY",environment())
            self.assertNotIn("CODEX_API_KEY",environment())
            with patch("yci.subscription.cli",return_value="codex"), patch("subprocess.run") as proc:
                proc.return_value = subprocess.CompletedProcess([],0,b"Logged in using API key",b"")
                with self.assertRaises(Blocked):
                    verify()

    async def workflow(self):
        path = self.root/"sample.mp4"
        subprocess.run([require("ffmpeg"),"-v","error","-f","lavfi","-i",
            "testsrc2=size=160x120:rate=30:duration=10","-f","lavfi","-i",
            "sine=frequency=440:duration=10","-c:v","libx264","-c:a","aac",str(path)],check=True)
        env = dict(os.environ,YCI_AUTO_REVIEW="off",YCI_RESEARCH_ROOT=str(self.root/"research"),
            YCI_WORK_ROOT=str(self.root/"instance"), YCI_OUTPUT_ROOT=str(self.root/"exports"),
            YCI_MEDIA_ROOTS=str(self.root),YCI_BRIDGE_PORT="0")
        params = StdioServerParameters(command=sys.executable, args=[str(ROOT/"yci_mcp.py")],
                                      env=env,cwd=str(ROOT))
        async with stdio_client(params) as streams, ClientSession(*streams) as s:
            await s.initialize()
            async def call(tool, **args):
                result = await s.call_tool(tool,args)
                self.assertFalse(result.isError,str(result.content[0])[:500])
                return result.structuredContent
            media = await call("import_media",path=str(path))
            saved = await call("research_niche",niche="Art",query="test",urls=[LINK],media_id=media["media_id"])
            job = await call("get_job",job_id=saved["job"]["job_id"],wait_seconds=20)
            self.assertEqual(job["status"],"done",job)
            item = json.loads(Path(saved["json_path"]).read_bytes())["items"][0]
            self.assertEqual([f["index"] for f in item["frames"]],list(range(300)))
            self.assertIsNotNone(item["frames"][100]["audio_rms_dbfs"])
            self.assertAlmostEqual(item["frames"][299]["pts_ms"],9966.667,places=2)
            ref = dict(niche="Art", post_id=POST)
            page = await call("get_frame_range",**ref,start_index=23)
            self.assertEqual(page["next_index"],47)
            pics = await s.call_tool("view_research_frames",dict(**ref,start_index=23,limit=2))
            self.assertEqual(sum(c.type=="image" for c in pics.content),2,str(pics.content[0])[:300])
            audio = await s.call_tool("listen_research_audio",dict(**ref,duration_ms=250))
            self.assertEqual(sum(c.type=="audio" for c in audio.content),1,str(audio.content[0])[:300])
            review = await call("save_frame_review", **ref,version=job["result"]["version"],
                descriptions=[dict(index=23,visual="Test pattern")],
                findings=[dict(kind="visual_hook",first_frame=0,last_frame=23,finding="Changing colours")])
            self.assertEqual(review["frames_described"],1)
            self.assertEqual(json.loads(Path(saved["json_path"]).read_bytes())["items"][0]["frames"][23]["visual"],"Test pattern")
