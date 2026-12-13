"""The local bridge, driven by a fake extension speaking real WebSocket frames."""

import asyncio
import base64
import json
import os
import socket
import struct

import pytest

from yci.bridge import Bridge, BridgeError, load_token


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeExtension:
    """A minimal WebSocket client (client frames are masked, as browsers do)."""

    def __init__(self, port, origin="chrome-extension://abcdefghijklmnop", host=None):
        self.port, self.origin = port, origin
        self.host = host or f"127.0.0.1:{port}"

    async def open(self) -> str:
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", self.port)
        key = base64.b64encode(os.urandom(16)).decode()
        self.writer.write((f"GET /ws HTTP/1.1\r\nHost: {self.host}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                           f"Sec-WebSocket-Version: 13\r\nOrigin: {self.origin}\r\n\r\n").encode())
        head = await self.reader.readuntil(b"\r\n\r\n")
        return head.decode().split("\r\n")[0]

    async def send(self, data, opcode=1):
        payload = json.dumps(data).encode() if opcode == 1 else data
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        self.writer.write(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        await self.writer.drain()

    async def recv(self):
        b1, b2 = await self.reader.readexactly(2)
        n = b2 & 0x7F
        if n == 126:
            (n,) = struct.unpack("!H", await self.reader.readexactly(2))
        elif n == 127:
            (n,) = struct.unpack("!Q", await self.reader.readexactly(8))
        data = await self.reader.readexactly(n)
        if b1 & 0x0F == 8:
            return {"closed": struct.unpack("!H", data[:2])[0] if len(data) >= 2 else None}
        return json.loads(data)


SELECTION = {"url": "https://www.tiktok.com/@a/video/7400000000000000001", "title": "A post"}


@pytest.fixture()
def work(tmp_path):
    return tmp_path / "w"


def run(coro):
    return asyncio.run(coro)


async def paired(bridge, selection=SELECTION):
    ext = FakeExtension(bridge.port)
    assert "101" in await ext.open()
    await ext.send({"type": "hello", "token": bridge.token, "version": "1.0.0",
                    "selection": selection})
    assert (await ext.recv())["type"] == "welcome"
    return ext


def test_token_file_is_private_and_stable(work):
    a = load_token(work)
    assert load_token(work) == a and len(a) >= 24
    path = work / "bridge_token"
    if os.name == "nt":
        import subprocess
        acl = subprocess.check_output([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "[IO.File]::GetAccessControl($env:YCI_TEST_TOKEN)."
            "GetSecurityDescriptorSddlForm([Security.AccessControl.AccessControlSections]::Access)"
        ], env={**os.environ, "YCI_TEST_TOKEN": str(path)}, text=True)
        # Some Windows containers retain SYSTEM and Administrators entries.
        import re
        trustees = re.findall(r"\(A;[^;]*;FA;;;([^)]+)\)", acl)
        assert "OW" in trustees
        assert set(trustees) <= {"OW", "SY", "BA"}
        assert len(trustees) == acl.count("(")
    else:
        assert path.stat().st_mode & 0o777 == 0o600


def test_inspect_round_trip(work):
    async def go():
        b = Bridge(work, free_port(), inspect_timeout=3)
        assert await b.start() == "host"
        ext = await paired(b)
        assert (await b.status())["selected_tab"]["url"] == SELECTION["url"]

        async def answer():
            req = await ext.recv()
            assert req["type"] == "inspect"
            await ext.send({"type": "result", "id": req["id"], "ok": True,
                            "capture": {"url": SELECTION["url"], "visible": []}})
        task = asyncio.create_task(answer())
        capture = await b.inspect()
        await task
        assert capture["url"] == SELECTION["url"]
        await b.stop()
    run(go())


def test_large_capture_message(work):
    async def go():
        b = Bridge(work, free_port(), inspect_timeout=3)
        await b.start()
        ext = await paired(b)

        async def answer():
            req = await ext.recv()
            await ext.send({"type": "result", "id": req["id"], "ok": True,
                            "capture": {"url": "u", "big": "x" * 300_000}})
        task = asyncio.create_task(answer())
        assert len((await b.inspect())["big"]) == 300_000
        await task
        await b.stop()
    run(go())


def test_refusals(work):
    async def go():
        b = Bridge(work, free_port(), inspect_timeout=1)
        await b.start()
        # A web page's origin is refused.
        assert "403" in await FakeExtension(b.port, origin="https://evil.example").open()
        # A wrong Host header (DNS rebinding) is refused.
        assert "421" in await FakeExtension(b.port, host="evil.example:80").open()
        # A wrong pairing code is refused and the connection closed.
        ext = FakeExtension(b.port)
        await ext.open()
        await ext.send({"type": "hello", "token": "wrong"})
        assert (await ext.recv())["code"] == "bad_pairing_code"
        assert (await ext.recv())["closed"] == 4003
        # Binary frames close the connection.
        ext = await paired(b)
        await ext.send(b"\x00\x01", opcode=2)
        assert (await ext.recv())["closed"] == 1003
        await b.stop()
    run(go())


def test_not_connected_no_selection_timeout_disconnect(work):
    async def go():
        b = Bridge(work, free_port(), inspect_timeout=0.5)
        await b.start()
        with pytest.raises(BridgeError) as e:
            await b.inspect()
        assert e.value.code == "extension_not_connected"

        ext = await paired(b, selection=None)
        with pytest.raises(BridgeError) as e:
            await b.inspect()
        assert e.value.code == "no_tab_selected"

        await ext.send({"type": "selection", "tab": SELECTION})
        await asyncio.sleep(0.05)
        with pytest.raises(BridgeError) as e:  # the extension never answers
            await b.inspect()
        assert e.value.code == "inspect_timeout"

        b.inspect_timeout = 3
        task = asyncio.create_task(b.inspect())
        await ext.recv()
        ext.writer.close()  # the browser closes
        with pytest.raises(BridgeError) as e:
            await task
        assert e.value.code == "bridge_disconnected"

        ext = await paired(b)
        task = asyncio.create_task(b.inspect())
        req = await ext.recv()
        await ext.send({"type": "result", "id": req["id"], "ok": False, "code": "tab_closed",
                        "message": "The selected tab was closed."})
        with pytest.raises(BridgeError) as e:
            await task
        assert e.value.code == "tab_closed"
        await b.stop()
    run(go())


def test_second_server_relays_and_takes_over(work):
    async def go():
        port = free_port()
        host = Bridge(work, port, inspect_timeout=3)
        relay = Bridge(work, port, inspect_timeout=3)
        assert await host.start() == "host"
        assert await relay.start() == "relay"
        ext = await paired(host)
        assert (await relay.status())["extension_connected"] is True

        async def answer():
            req = await ext.recv()
            await ext.send({"type": "result", "id": req["id"], "ok": True,
                            "capture": {"url": "via relay"}})
        task = asyncio.create_task(answer())
        assert (await relay.inspect())["url"] == "via relay"
        await task

        await host.stop()
        with pytest.raises(BridgeError) as e:
            await relay.inspect()
        assert e.value.code == "extension_not_connected" and relay.mode == "host"
        await relay.stop()
    run(go())


def test_relay_needs_the_code(work):
    async def go():
        b = Bridge(work, free_port())
        await b.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", b.port)
        writer.write(f"GET /relay/status HTTP/1.1\r\nHost: 127.0.0.1:{b.port}\r\n"
                     "X-YCI-Token: nope\r\n\r\n".encode())
        assert b"403" in await reader.readline()
        reader, writer = await asyncio.open_connection("127.0.0.1", b.port)
        writer.write(f"GET /relay/status HTTP/1.1\r\nHost: 127.0.0.1:{b.port}\r\n"
                     f"X-YCI-Token: {b.token}\r\nOrigin: https://evil.example\r\n\r\n".encode())
        assert b"403" in await reader.readline()
        await b.stop()
    run(go())
