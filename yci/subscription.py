"""Run the official CLI with saved ChatGPT authentication only."""
import asyncio
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

MODEL = "gpt-6.3-astra"
Mode = Literal["smart","deep","exhaustive"]


class Blocked(Exception):
    pass


def environment():
    return {k:v for k,v in os.environ.items() if not k.upper().startswith(("OPENAI_", "AZURE_OPENAI_", "CODEX_"))
            or k.upper() in ("CODEX_HOME",)}


def cli():
    path = os.getenv("YCI_CODEX_CLI") or shutil.which("codex") or os.getenv("CODEX_APP_RUNTIME_CLI_PATH")
    if not path or not Path(path).is_file():
        raise Blocked("Codex CLI unavailable. Set YCI_CODEX_CLI to the executable.")
    return str(Path(path).resolve())


def verify():
    result = subprocess.run([cli(),"login","status"],capture_output=True,env=environment(),timeout=20)
    if result.returncode or b"Logged in using ChatGPT" not in result.stdout+result.stderr:
        raise Blocked("A ChatGPT CLI login is required. No API fallback.")
    return "chatgpt"


async def execute(prompt,images):
    await asyncio.to_thread(verify)
    with tempfile.TemporaryDirectory(prefix="yosh-astra-") as temp:
        root = Path(temp)
        args = [cli(),"exec","--ignore-user-config","--ephemeral","--skip-git-repo-check",
                "--sandbox","read-only","--disable","shell_tool","--disable","unified_exec",
                "--disable","plugins","-c",'forced_login_method="chatgpt"',"-c",'web_search="disabled"',
                "-m",MODEL,"-o","result.json"]
        for i,img in enumerate(images):
            file = root/f"frame-{i:02d}.jpg"
            file.write_bytes(img)
            args.extend(["-i",str(file)])
        proc = await asyncio.create_subprocess_exec(*args,"-",cwd=temp,env=environment(),
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
        try:
            _,err = await asyncio.wait_for(proc.communicate(prompt.encode("utf8")),300)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        out = root/"result.json"
        if proc.returncode or not out.is_file():
            msg = err.decode(errors="replace").lower()
            for token, reason in (("usage limit","subscription usage limit"),("not supported","model or feature unsupported"),
                                  ("401","login expired"),("failed to initialize","runtime initialization failed"),
                                  ("stream disconnected","connection interrupted"),("access is denied","local access denied")):
                if token in msg:
                    raise Blocked("Codex CLI: "+reason)
            raise Blocked(f"Codex CLI exit {proc.returncode}. Check login, network and model availability.")
        return out.read_text(encoding="utf-8-sig").strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip()


def selection(lib,name,version,mode):
    from .library import slugify
    import json
    selected = []
    last = -10000
    last_level = -96
    with lib.db() as con:
        rows = con.execute("SELECT idx,data FROM frames WHERE slug=? AND version=? ORDER BY idx",
                           (slugify(name),version))
        for idx,raw in rows:
            frame = json.loads(raw)
            ms = frame["pts_ms"]
            level = frame["audio_rms_dbfs"]
            onset = level is not None and level > -35 and level-last_level >= 10
            last_level = level if level is not None else -96
            deep = mode == "deep"
            gap = (125 if deep else 500) if ms < 3000 else (500 if deep else 2500)
            if (mode=="exhaustive" or idx==0 or frame["possible_cut"] or ms-last>=gap
                    or deep and (onset or (frame["mean_pixel_change"] or 0)>12 and ms-last>=100)):
                selected.append(idx)
                last = ms
    if not selected:
        raise Blocked("No measured frames")
    if selected[-1] != idx:
        selected.append(idx)
    return selected
