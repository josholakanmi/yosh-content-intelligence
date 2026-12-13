"""Opt-in ChatGPT subscription smoke test. No user media or external post is fetched."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def run():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        path = root/"fixture.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
            "color=blue:size=320x180:rate=12:duration=1,drawbox=x=20:y=30:w=65:h=80:color=yellow:t=fill,"
            "drawbox=x=160:y=0:w=160:h=180:color=red:t=fill:enable='gte(t,0.5)'",
            "-f","lavfi","-i","sine=frequency=440:duration=1","-c:v","libx264","-c:a","aac",str(path)],check=True)
        env = dict(os.environ,YCI_AUTO_REVIEW="codex_cli",YCI_RESEARCH_ROOT=str(root/"data"),
            YCI_WORK_ROOT=str(root/"work"),YCI_OUTPUT_ROOT=str(root/"exports"),YCI_MEDIA_ROOTS=folder,
            YCI_BRIDGE_PORT="0")
        params = StdioServerParameters(command=sys.executable,args=[str(ROOT/"yci_mcp.py")],cwd=str(ROOT),env=env)
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            async def call(tool,**kwargs):
                response = await session.call_tool(tool,kwargs)
                if response.isError:
                    raise RuntimeError(response.content[0].text[:300])
                return response.structuredContent
            status = await call("get_auto_review_status")
            print(status,flush=True)
            assert status["authentication"]=="chatgpt" and status["paid_api_fallback"] is False
            record = await call("import_media",path=str(path))
            for mode in ("smart","deep","exhaustive"):
                saved = await call("research_niche",niche="Synthetic test",query="fixture",urls=["https://youtu.be/testclip123"],
                                   media_id=record["media_id"],mode=mode)
                while True:
                    job = await call("get_job",job_id=saved["job"]["job_id"],wait_seconds=45)
                    if job["status"] not in ("queued","running"):
                        break
                item = json.loads(Path(saved["json_path"]).read_bytes())["items"][0]
                a = item["analysis"]["automatic_review"]
                print(mode,a["status"],a.get("selected_frames"),a.get("error"),flush=True)
                assert job["status"]=="done" and a["status"]=="complete" and a["mode"]==mode, job
                assert len(item["frames"])==12 and not job["result"]["sync_pending"]
                assert all(item["frames"][i]["visual"] for b in a["batches"] for i in b["indices"])
                print(a["verdict"]["summary"][:240],flush=True)
                if mode=="exhaustive":
                    assert a["selected_frames"]==12 and item["analysis"]["frames_described"]==12


if __name__=="__main__":
    asyncio.run(run())
