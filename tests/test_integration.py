import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def run_game(project, port):
    env = {
        **os.environ,
        "UPLOAD_LABS_MCP_PORT": str(port),
        "XDG_DATA_HOME": str(project),
    }
    with (project / "godot.log").open("w") as log:
        process = subprocess.Popen(
            [
                "godot",
                "--headless",
                "--path",
                str(project),
                "--script",
                "res://desktop.gd",
            ],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            yield
        finally:
            process.terminate()
            process.wait(timeout=5)


async def stage(project, name):
    command = project / "stage"
    pending = project / "pending"
    pending.write_text(name)
    pending.replace(command)
    async with asyncio.timeout(3):
        while command.exists():
            await asyncio.sleep(0.02)


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4")
class DesktopSession(unittest.IsolatedAsyncioTestCase):
    async def test_live_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "project.godot").write_text("config_version=5\n")
            shutil.copytree(ROOT / "mods-unpacked", project / "mods-unpacked")
            shutil.copy(ROOT / "tests/desktop.gd", project)
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            server = StdioServerParameters(
                command=sys.executable,
                args=["-m", "upload_labs_mcp.server"],
                env={"UPLOAD_LABS_MCP_PORT": str(port)},
            )
            async with Client(stdio_client(server)) as client:
                tools = (await client.list_tools()).tools
                self.assertEqual(
                    {t.name for t in tools}, {"get_status", "get_graph", "get_node"}
                )
                self.assertTrue(all(t.annotations.read_only_hint for t in tools))

                async def read(name, **arguments):
                    reply = await client.call_tool(name, arguments)
                    self.assertFalse(reply.is_error, reply.content)
                    return reply.structured_content

                async def wait_for_mod():
                    for _ in range(100):
                        if (await read("get_status"))["status"] == "loading":
                            return
                        await asyncio.sleep(0.05)
                    self.fail((project / "godot.log").read_text())

                self.assertEqual((await read("get_status"))["status"], "offline")
                with run_game(project, port):
                    await wait_for_mod()
                    self.assertTrue((await client.call_tool("get_graph")).is_error)
                    await stage(project, "empty")
                    self.assertEqual((await read("get_status"))["status"], "ready")
                    self.assertEqual(
                        await read("get_graph"), {"nodes": [], "connections": []}
                    )
                    await stage(project, "branch")

                    # A client waiting to finish its line must not hold up MCP or the game.
                    reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    try:
                        writer.write(b'{"protocol":"upload-labs/1",')
                        await writer.drain()
                        graph = await read("get_graph")
                        writer.write(b'"method":"get_status"}\n')
                        await writer.drain()
                        line = await asyncio.wait_for(reader.readline(), timeout=2)
                        self.assertEqual(json.loads(line)["result"]["status"], "ready")
                    finally:
                        writer.close()
                        await writer.wait_closed()

                    ids = {node["name"]: node["id"] for node in graph["nodes"]}
                    self.assertEqual(set(ids), {"Source", "Left", "Right", "Isolated"})
                    output = {"node_id": ids["Source"], "port_id": "out"}
                    targets = [
                        {"node_id": ids[n], "port_id": "in"} for n in ("Left", "Right")
                    ]
                    self.assertCountEqual(
                        graph["connections"],
                        [{"from": output, "to": target} for target in targets],
                    )
                    (port_info,) = (await read("get_node", node_id=ids["Right"]))[
                        "ports"
                    ]
                    self.assertEqual(port_info["source"], output)
                    self.assertEqual(port_info["count"], 0)
                    self.assertIsNone(port_info["required"])
                    self.assertEqual(port_info["production"], 2.5)
                    await stage(project, "disconnect")
                    self.assertEqual(
                        (await read("get_graph"))["connections"],
                        [{"from": output, "to": targets[0]}],
                    )
                    (port_info,) = (await read("get_node", node_id=ids["Right"]))[
                        "ports"
                    ]
                    self.assertIsNone(port_info["source"])
                    await stage(project, "delete")
                    stale = await client.call_tool(
                        "get_node", {"node_id": ids["Right"]}
                    )
                    self.assertTrue(stale.is_error)
                    self.assertIn("node_not_found", stale.content[0].text)

                self.assertEqual((await read("get_status"))["status"], "offline")
                with run_game(project, port):
                    await wait_for_mod()
                    await stage(project, "empty")
                    self.assertEqual((await read("get_graph"))["nodes"], [])
