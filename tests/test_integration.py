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
STEAMAPPS = Path("Steam Library/steamapps")
ROAMING = STEAMAPPS / "compatdata/3606890/pfx/drive_c/users/steamuser/AppData/Roaming"


def prepare_game(project):
    (project / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/name="Upload Labs"\n'
        'config/use_custom_user_dir=true\nconfig/custom_user_dir_name="Upload Labs"\n'
    )
    shutil.copytree(ROOT / "mods-unpacked", project / "mods-unpacked")
    shutil.copy(ROOT / "tests/desktop.gd", project)
    steamapps = project / "Steam/steamapps"
    steamapps.mkdir(parents=True)
    library = project / STEAMAPPS
    (project / ROAMING).mkdir(parents=True)
    (library / "appmanifest_3606890.acf").touch()
    (steamapps / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n"0"\n{{\n"path" "{library.parent}"\n}}\n}}\n'
    )


def free_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


def client_for(project, port):
    return Client(
        stdio_client(
            StdioServerParameters(
                command=sys.executable,
                args=["-m", "upload_labs_mcp.server"],
                env={"UPLOAD_LABS_MCP_PORT": str(port), "XDG_DATA_HOME": str(project)},
            )
        )
    )


@contextmanager
def run_game(project, port):
    env = {
        **os.environ,
        "UPLOAD_LABS_MCP_PORT": str(port),
        "XDG_DATA_HOME": str(project / ROAMING),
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
    return json.loads((project / "controls.json").read_text())


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4")
class DesktopSession(unittest.IsolatedAsyncioTestCase):
    async def test_live_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            prepare_game(project)
            port = free_port()
            async with client_for(project, port) as client:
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
                    await stage(project, "on")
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

    async def test_preferences(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        initial_port = free_port()
        async with client_for(project, initial_port) as client:

            async def status():
                result = await client.call_tool("get_status")
                self.assertFalse(result.is_error, result.content)
                return result.structured_content["status"]

            with run_game(project, initial_port):
                initial = await stage(project, "inspect")
                self.assertEqual(
                    initial, {"enabled": False, "port": str(initial_port), "error": ""}
                )
                self.assertEqual(await status(), "offline")
                self.assertTrue((await stage(project, "on"))["enabled"])
                self.assertEqual(await status(), "loading")
                with socket.socket() as busy:
                    busy.bind(("127.0.0.1", 0))
                    busy.listen()
                    for port in (
                        "0",
                        "65536",
                        "5.2",
                        "abc",
                        str(busy.getsockname()[1]),
                    ):
                        rejected = await stage(project, f"apply {port}")
                        self.assertTrue(rejected["error"])
                        self.assertTrue(rejected["enabled"])
                        self.assertEqual(await status(), "loading")
                new_port = free_port()
                changed = await stage(project, f"enter {new_port}")
                self.assertEqual(changed["error"], "")
                self.assertEqual(await status(), "loading")
                with self.assertRaises(ConnectionRefusedError):
                    await asyncio.open_connection("127.0.0.1", initial_port)

            with run_game(project, initial_port):
                saved = await stage(project, "inspect")
                self.assertEqual(
                    saved, {"enabled": True, "port": str(new_port), "error": ""}
                )
                reader, writer = await asyncio.open_connection("127.0.0.1", new_port)
                try:
                    writer.write(b'{"protocol":')
                    await writer.drain()
                    await asyncio.sleep(0.1)
                    self.assertFalse((await stage(project, "off"))["enabled"])
                    self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
                finally:
                    writer.close()
                    await writer.wait_closed()
                self.assertEqual(await status(), "offline")
                self.assertEqual(
                    (await stage(project, f"apply {initial_port}"))["error"], ""
                )
                with self.assertRaises(ConnectionRefusedError):
                    await asyncio.open_connection("127.0.0.1", initial_port)

            with run_game(project, new_port):
                saved = await stage(project, "inspect")
                self.assertEqual(
                    saved, {"enabled": False, "port": str(initial_port), "error": ""}
                )
                self.assertEqual(await status(), "offline")
