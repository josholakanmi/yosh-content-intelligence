"""Local bridge between the Chrome extension and the MCP server (PRD R01).

* Listens on 127.0.0.1 only (default port 8766) and checks the Host header, so web pages
  cannot reach it through DNS tricks.
* The extension connects over a WebSocket from its own chrome-extension:// origin and must
  send the pairing code first. Web pages cannot open the connection: their Origin is
  refused, and they do not have the code.
* Only the tab the user chose in the extension is ever read. The bridge can ask the
  extension to read *that* tab again, nothing else: it cannot list or pick tabs.
* One MCP server process hosts the bridge. Others (another client open at the same time)
  relay to it over HTTP with the same code.

The WebSocket support is a minimal RFC 6455 server (text frames, ping/pong, close), so
no extra library is needed.

Pairing code:  .venv/bin/python -m yci.bridge pair
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import sys
import time
import uuid
from pathlib import Path

import httpx

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 4 * 1024 * 1024
MAX_HEAD = 8192
HELLO_TIMEOUT = 5
DEFAULT_PORT = 8766
TOKEN_FILE = "bridge_token"
PROTOCOL = 1


def log(message: str) -> None:
    """Bridge events go to stderr, which MCP clients keep in their server logs."""
    print(f"[yci bridge] {time.strftime('%H:%M:%S')} {message}", file=sys.stderr, flush=True)


class BridgeError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _protect_windows_token(path: Path) -> None:
    """Disable inherited access and grant full control only to the file owner."""
    import ctypes as ct
    from ctypes import wintypes as wt

    security = ct.WinDLL("advapi32", use_last_error=True)
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wt.LPCWSTR, wt.DWORD, ct.POINTER(ct.c_void_p), ct.c_void_p]
    convert.restype = wt.BOOL
    apply_acl = security.SetFileSecurityW
    apply_acl.argtypes = [wt.LPCWSTR, wt.DWORD, ct.c_void_p]
    apply_acl.restype = wt.BOOL
    descriptor = ct.c_void_p()
    if not convert("D:P(A;;FA;;;OW)", 1, ct.byref(descriptor), None):
        raise ct.WinError(ct.get_last_error())
    try:
        # PROTECTED_DACL_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
        if not apply_acl(str(path), 0x80000004, descriptor):
            raise ct.WinError(ct.get_last_error())
    finally:
        ct.windll.kernel32.LocalFree(descriptor)


def load_token(work_root: Path) -> str:
    path = work_root / TOKEN_FILE
    work_root.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as f:
                if os.name == "nt":
                    _protect_windows_token(path)
                # Letters and digits only, so a double-click in Terminal selects it all.
                f.write(secrets.token_hex(16))
    token = path.read_text().strip()
    if len(token) < 24:
        raise SystemExit(f"{path} is too short; delete it to make a new pairing code.")
    return token


# --- minimal WebSocket framing ------------------------------------------------------------

class WebSocket:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer
        self.closed = False
        self._send_lock = asyncio.Lock()

    async def _frame(self) -> tuple[int, bool, bytes]:
        b1, b2 = await self.reader.readexactly(2)
        fin, opcode = bool(b1 & 0x80), b1 & 0x0F
        if b1 & 0x70:
            raise ConnectionError("reserved bits set")
        if not b2 & 0x80:
            raise ConnectionError("client frames must be masked")
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", await self.reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await self.reader.readexactly(8))
        if length > MAX_MESSAGE:
            raise ConnectionError("message too large")
        mask = await self.reader.readexactly(4)
        data = bytearray(await self.reader.readexactly(length))
        for i in range(length):
            data[i] ^= mask[i % 4]
        return opcode, fin, bytes(data)

    async def receive(self) -> str | None:
        """The next text message, or None when the connection closes."""
        parts: list[bytes] = []
        size = 0
        while True:
            try:
                opcode, fin, data = await self._frame()
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                self.closed = True
                return None
            if opcode == 0x8:  # close
                await self._send(0x8, data[:2])
                self.closed = True
                return None
            if opcode == 0x9:  # ping
                await self._send(0xA, data)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x2:
                await self.close(1003)
                return None
            if opcode not in (0x0, 0x1):
                await self.close(1002)
                return None
            parts.append(data)
            size += len(data)
            if size > MAX_MESSAGE:
                await self.close(1009)
                return None
            if fin:
                try:
                    return b"".join(parts).decode("utf-8")
                except UnicodeDecodeError:
                    await self.close(1007)
                    return None

    async def _send(self, opcode: int, payload: bytes) -> None:
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack("!H", n)
        else:
            head += bytes([127]) + struct.pack("!Q", n)
        async with self._send_lock:
            self.writer.write(head + payload)
            await self.writer.drain()

    async def send_json(self, data: dict) -> None:
        await self._send(0x1, json.dumps(data).encode())

    async def close(self, code: int = 1000) -> None:
        if not self.closed:
            self.closed = True
            try:
                await self._send(0x8, struct.pack("!H", code))
            except OSError:
                pass
        self.writer.close()


async def read_http_head(reader: asyncio.StreamReader) -> tuple[str, str, dict[str, str]]:
    raw = await reader.readuntil(b"\r\n\r\n")
    if len(raw) > MAX_HEAD:
        raise ValueError("header too large")
    lines = raw.decode("latin-1").split("\r\n")
    method, target, _ = lines[0].split(" ", 2)
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return method, target, headers


def http_response(writer, status: int, body: dict | None = None) -> None:
    reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found",
              421: "Misdirected Request", 426: "Upgrade Required"}.get(status, "Error")
    payload = json.dumps(body or {}).encode()
    writer.write((f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n"
                  f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n").encode()
                 + payload)


# --- the bridge ---------------------------------------------------------------------------

class Bridge:
    def __init__(self, work_root: Path, port: int = DEFAULT_PORT, inspect_timeout: float = 15):
        self.token = load_token(work_root)
        self.port = port
        self.inspect_timeout = inspect_timeout
        self.mode: str = "stopped"  # host | relay | stopped
        self.server: asyncio.base_events.Server | None = None
        self.ext: WebSocket | None = None
        self.ext_info: dict = {}
        self.selection: dict | None = None
        self.pending: dict[str, asyncio.Future] = {}

    @property
    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    async def start(self) -> str:
        try:
            self.server = await asyncio.start_server(self._handle, "127.0.0.1", self.port,
                                                     limit=MAX_HEAD * 2)
            self.mode = "host"
        except OSError:
            self.mode = "relay"
        return self.mode

    async def stop(self) -> None:
        if self.ext:
            await self.ext.close(1001)
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None
        for fut in self.pending.values():
            if not fut.done():
                fut.cancel()
        self.mode = "stopped"

    # --- connections ----------------------------------------------------------------

    async def _handle(self, reader, writer) -> None:
        try:
            method, target, headers = await asyncio.wait_for(read_http_head(reader), 10)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                ValueError, OSError):
            writer.close()
            return
        if headers.get("host", "") not in self.allowed_hosts:
            log(f"refused: wrong Host header {headers.get('host', '')[:80]!r}")
            http_response(writer, 421, {"error": "wrong host"})
            writer.close()
            return
        path = target.split("?", 1)[0]
        if path == "/ws":
            await self._websocket(reader, writer, headers)
            return
        if path.startswith("/relay/"):
            await self._relay_request(reader, writer, method, path, headers)
            return
        http_response(writer, 404, {"error": "not found"})
        writer.close()

    async def _websocket(self, reader, writer, headers) -> None:
        origin = headers.get("origin", "")
        key = headers.get("sec-websocket-key", "")
        if not origin.startswith("chrome-extension://"):
            log(f"refused: WebSocket from origin {origin[:80]!r} (only the extension may connect)")
            http_response(writer, 403, {"error": "only the Yosh extension may connect"})
            writer.close()
            return
        if headers.get("upgrade", "").lower() != "websocket" or not key:
            http_response(writer, 426, {"error": "websocket upgrade required"})
            writer.close()
            return
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        await writer.drain()
        ws = WebSocket(reader, writer)
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive(), HELLO_TIMEOUT) or "{}")
        except (asyncio.TimeoutError, json.JSONDecodeError, TypeError):
            log("refused: the extension did not send its pairing code in time")
            await ws.close(4001)
            return
        if not (isinstance(hello, dict) and hello.get("type") == "hello" and
                hmac.compare_digest(str(hello.get("token", "")), self.token)):
            log("refused: wrong pairing code")
            await ws.send_json({"type": "error", "code": "bad_pairing_code",
                                "message": "The pairing code is wrong. Run: .venv/bin/python "
                                           "-m yci.bridge pair"})
            await ws.close(4003)
            return
        if self.ext and not self.ext.closed:
            await self.ext.close(4000)  # a newer connection replaces the old one
        self.ext = ws
        self.ext_info = {"origin": origin, "version": str(hello.get("version"))[:20],
                         "connected_at": time.time()}
        sel = hello.get("selection")
        self.selection = self._clean_selection(sel) if sel else None
        await ws.send_json({"type": "welcome", "protocol": PROTOCOL})
        log(f"extension connected ({origin[:60]}), shared tab: "
            f"{(self.selection or {}).get('url', 'none')[:100]}")
        while True:
            text = await ws.receive()
            if text is None:
                break
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            kind = msg.get("type")
            if kind == "selection":
                self.selection = self._clean_selection(msg.get("tab"))
            elif kind == "result":
                fut = self.pending.get(str(msg.get("id")))
                if fut and not fut.done():
                    fut.set_result(msg)
            elif kind == "ping":
                await ws.send_json({"type": "pong"})
        if self.ext is ws:
            log("extension disconnected")
            self.ext = None
            for fut in self.pending.values():
                if not fut.done():
                    fut.set_exception(BridgeError("bridge_disconnected",
                                                  "The extension disconnected."))

    @staticmethod
    def _clean_selection(tab) -> dict | None:
        if not isinstance(tab, dict) or not tab.get("url"):
            return None
        return {"url": str(tab["url"])[:2048], "title": str(tab.get("title") or "")[:300],
                "selected_at": str(tab.get("selected_at") or "")[:40]}

    async def _relay_request(self, reader, writer, method, path, headers) -> None:
        if "origin" in headers or not hmac.compare_digest(
                headers.get("x-yci-token", ""), self.token):
            http_response(writer, 403, {"error": "forbidden"})
            writer.close()
            return
        if path == "/relay/status" and method == "GET":
            http_response(writer, 200, self._local_status())
        elif path == "/relay/inspect" and method == "POST":
            try:
                http_response(writer, 200, {"ok": True, "result": await self._inspect_local()})
            except BridgeError as exc:
                http_response(writer, 200, {"ok": False, "code": exc.code,
                                            "message": exc.message})
        else:
            http_response(writer, 404, {"error": "not found"})
        try:
            await writer.drain()
        finally:
            writer.close()

    # --- what the MCP tools call ----------------------------------------------------

    def _local_status(self) -> dict:
        return {
            "extension_connected": bool(self.ext and not self.ext.closed),
            "selected_tab": self.selection,
        }

    async def _inspect_local(self) -> dict:
        if not (self.ext and not self.ext.closed):
            raise BridgeError("extension_not_connected",
                              "The Yosh Chrome extension is not connected. Ask the user to "
                              "open a post in Chrome, click the Yosh extension button and "
                              "choose 'Use this tab'.")
        if not self.selection:
            raise BridgeError("no_tab_selected",
                              "No tab is selected. Ask the user to open the post in Chrome, "
                              "click the Yosh extension button and choose 'Use this tab'. "
                              "The assistant cannot choose tabs itself.")
        req_id = uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        self.pending[req_id] = fut
        try:
            await self.ext.send_json({"type": "inspect", "id": req_id})
            msg = await asyncio.wait_for(fut, self.inspect_timeout)
        except asyncio.TimeoutError:
            raise BridgeError("inspect_timeout", "The extension did not answer in time. The "
                                                 "page may still be loading; try again.")
        finally:
            self.pending.pop(req_id, None)
        if not msg.get("ok"):
            raise BridgeError(str(msg.get("code") or "inspect_failed")[:50],
                              str(msg.get("message") or "The tab could not be read.")[:500])
        capture = msg.get("capture")
        if not isinstance(capture, dict):
            raise BridgeError("inspect_failed", "The extension sent no page data.")
        return capture

    async def _relay(self, method: str, path: str) -> dict:
        try:
            async with httpx.AsyncClient(timeout=self.inspect_timeout + 5) as client:
                resp = await client.request(method, f"http://127.0.0.1:{self.port}{path}",
                                            headers={"X-YCI-Token": self.token})
        except httpx.HTTPError:
            # The host has gone away: try to become the host.
            if await self.start() == "host":
                raise BridgeError("extension_not_connected",
                                  "The bridge has just restarted. Ask the user to click the "
                                  "Yosh extension button so it reconnects, then try again.")
            raise BridgeError("bridge_unreachable", "The local bridge is not answering.")
        if resp.status_code != 200:
            raise BridgeError("bridge_unreachable",
                              f"Port {self.port} is used by something else, or it has a "
                              "different pairing code.")
        return resp.json()

    async def status(self) -> dict:
        if self.mode == "relay":
            data = await self._relay("GET", "/relay/status")
        else:
            data = self._local_status()
        return {"bridge": self.mode, "port": self.port, **data}

    async def inspect(self) -> dict:
        if self.mode == "relay":
            data = await self._relay("POST", "/relay/inspect")
            if not data.get("ok"):
                raise BridgeError(data.get("code", "inspect_failed"), data.get("message", ""))
            return data["result"]
        return await self._inspect_local()


def main(argv: list[str] | None = None) -> None:
    """pair: show the pairing code and copy it to the clipboard. pair --new: make a new one
    (the extension must then be paired again, and running servers restarted)."""
    import shutil
    import subprocess
    from .config import Settings
    args = sys.argv[1:] if argv is None else argv
    if args[:1] != ["pair"] or any(a not in ("--new", "--quiet") for a in args[1:]):
        raise SystemExit("Usage: .venv/bin/python -m yci.bridge pair [--new]")
    work_root = Settings.from_env().work_root
    if "--new" in args:
        (work_root / TOKEN_FILE).unlink(missing_ok=True)
    token = load_token(work_root)
    copied = False
    clipboard = shutil.which("pbcopy") or shutil.which("clip")  # macOS, Windows
    if clipboard:
        copied = subprocess.run([clipboard], input=token.encode()).returncode == 0
    if "--quiet" not in args:
        print(token)
    print("Copied to the clipboard: paste it into the extension's Pairing box." if copied
          else "Copy the line above into the extension's Pairing box.", file=sys.stderr)


if __name__ == "__main__":
    main()
