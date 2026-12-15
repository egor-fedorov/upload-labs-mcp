import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from support import GODOT, stdio_command

ROOT = Path(__file__).resolve().parents[1]
STEAMAPPS = Path("Steam Library/steamapps")
ROAMING = (
    Path("AppData/Roaming")
    if os.name == "nt"
    else STEAMAPPS / "compatdata/3606890/pfx/drive_c/users/steamuser/AppData/Roaming"
)


def prepare_game(project):
    (project / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/name="Upload Labs"\n'
        'config/use_custom_user_dir=true\nconfig/custom_user_dir_name="Upload Labs"\n'
    )
    if archive := os.environ.get("UPLOAD_LABS_TEST_MOD_ZIP"):
        with ZipFile(archive) as mod:
            mod.extractall(project)
    else:
        shutil.copytree(ROOT / "mods-unpacked", project / "mods-unpacked")
    shutil.copy(ROOT / "tests/desktop.gd", project)
    shutil.copytree(ROOT / "tests/stock_fixture", project, dirs_exist_ok=True)
    steamapps = project / "Steam/steamapps"
    steamapps.mkdir(parents=True)
    library = project / STEAMAPPS
    (project / ROAMING).mkdir(parents=True)
    (library / "common/Upload Labs").mkdir(parents=True)
    (library / "common/Upload Labs/Upload Labs.exe").touch()
    (library / "appmanifest_3606890.acf").write_text(
        '"AppState" { "appid" "3606890" "installdir" "Upload Labs" }'
    )
    (steamapps / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n"0"\n{{\n"path" "{library.parent.as_posix()}"\n}}\n}}\n'
    )


def free_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


def client_env(project, port):
    return {
        "UPLOAD_LABS_MCP_PORT": str(port),
        "XDG_DATA_HOME": str(project),
        "XDG_STATE_HOME": str(project / "state"),
        "APPDATA": str(project / ROAMING),
        "LOCALAPPDATA": str(project / "AppData/Local"),
        "UPLOAD_LABS_MCP_STEAM_ROOT": str(project / "Steam"),
    }


def client_for(project, port):
    command, *args = stdio_command(project)
    return Client(
        stdio_client(StdioServerParameters(command=command, args=args, env=client_env(project, port)))
    )


@contextmanager
def run_game(project, port):
    env = {
        **os.environ,
        "UPLOAD_LABS_MCP_PORT": str(port),
        "XDG_DATA_HOME": str(project / ROAMING),
        "APPDATA": str(project / ROAMING),
    }
    with (project / "godot.log").open("w") as log:
        process = subprocess.Popen(
            [
                GODOT,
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
    try:
        async with asyncio.timeout(12):
            while command.exists():
                await asyncio.sleep(0.02)
    except TimeoutError as exc:
        output = (project / "godot.log").read_text(encoding="utf-8", errors="replace")
        raise AssertionError(f"Godot did not finish {name!r}.\n{output[-4000:]}") from exc
    return json.loads((project / "controls.json").read_text(encoding="utf-8"))


class DesktopSession(unittest.IsolatedAsyncioTestCase):
    async def test_live_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            prepare_game(project)
            port = free_port()
            async with client_for(project, port) as client:
                tools = (await client.list_tools()).tools
                names = {t.name for t in tools}
                local_state = {"snapshot", "observe"}
                self.assertEqual(
                    names,
                    {
                        "get_status",
                        "get_graph",
                        "get_node",
                        "list_groups",
                        "get_graph_page",
                        "query_graph",
                        "compare_snapshots",
                        "list_archives",
                        "diagnose",
                    }
                    | local_state,
                )
                self.assertEqual({t.name for t in tools if not t.annotations.read_only_hint}, local_state)
                self.assertTrue(all(tool.output_schema["type"] == "object" for tool in tools))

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

                async with asyncio.timeout(5):
                    self.assertEqual((await read("get_status"))["reason"], "not_listening")
                with run_game(project, port):
                    await stage(project, "on")
                    await wait_for_mod()
                    self.assertTrue((await client.call_tool("get_graph")).is_error)
                    await stage(project, "empty")
                    self.assertEqual((await read("get_status"))["status"], "ready")
                    self.assertEqual(await read("get_graph"), {"nodes": [], "connections": []})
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
                    targets = [{"node_id": ids[n], "port_id": "in"} for n in ("Left", "Right")]
                    self.assertCountEqual(
                        graph["connections"],
                        [{"from": output, "to": target} for target in targets],
                    )
                    (port_info,) = (await read("get_node", node_id=ids["Right"]))["ports"]
                    self.assertEqual(port_info["source"], output)
                    self.assertEqual(port_info["count"], 0)
                    self.assertIsNone(port_info["required"])
                    self.assertEqual(port_info["production"], 2.5)
                    await stage(project, "disconnect")
                    self.assertEqual(
                        (await read("get_graph"))["connections"],
                        [{"from": output, "to": targets[0]}],
                    )
                    (port_info,) = (await read("get_node", node_id=ids["Right"]))["ports"]
                    self.assertIsNone(port_info["source"])
                    await stage(project, "delete")
                    stale = await client.call_tool("get_node", {"node_id": ids["Right"]})
                    self.assertTrue(stale.is_error)
                    self.assertIn("node_not_found", stale.content[0].text)

                self.assertEqual((await read("get_status"))["status"], "offline")
                with run_game(project, port):
                    await wait_for_mod()
                    await stage(project, "empty")
                    self.assertEqual((await read("get_graph"))["nodes"], [])

    async def test_graph_filters(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        async with client_for(project, port) as client:

            async def read(name, **params):
                reply = await client.call_tool(name, params)
                self.assertFalse(reply.is_error, reply.content)
                return reply.structured_content

            async def graph_names(expected, **params):
                graph = await read("get_graph", **params)
                self.assertCountEqual([n["name"] for n in graph["nodes"]], expected)
                return graph

            with run_game(project, port):
                await stage(project, "on")
                await stage(project, "empty")
                await stage(project, "scopes")
                status = await read("get_status")
                self.assertTrue(status["supports_graph_filters"])
                self.assertTrue(status["supports_graph_ports"])
                manifest = project / "mods-unpacked/EgorFedorov-UploadLabsMCP/manifest.json"
                mod_version = json.loads(manifest.read_text())["version_number"]
                self.assertEqual(status["mod_version"], mod_version)
                self.assertEqual(status["server_version"], mod_version)
                doctor = await asyncio.create_subprocess_exec(
                    *stdio_command(project),
                    "doctor",
                    "--json",
                    env={**os.environ, **client_env(project, port)},
                    stdout=asyncio.subprocess.PIPE,
                )
                stdout, _ = await asyncio.wait_for(doctor.communicate(), timeout=20)
                self.assertEqual(doctor.returncode, 0, stdout)
                report = json.loads(stdout)
                self.assertEqual((report["code"], report["port"]), ("ready", port))
                self.assertEqual(report["settings_source"], "windows" if os.name == "nt" else "proton")
                self.assertEqual(report["game"]["mod_version"], mod_version)
                groups = await read("list_groups")
                counts = {c["id"]: c["node_count"] for c in groups["categories"]}
                self.assertEqual(
                    counts,
                    {
                        "network": 1,
                        "hacking": 2,
                        "research": 1,
                        "mod_power": 1,
                        "uncategorized": 1,
                        "factory": 0,
                        "utility": 2,
                    },
                )
                a, b = groups["node_groups"]
                self.assertEqual(a["name"], b["name"])
                self.assertNotEqual(a["id"], b["id"])

                hacking = ["Hack", "Isolated"]
                internal = await graph_names(hacking, categories=["hacking"])
                self.assertEqual(internal["connections"], [])
                expanded = await graph_names(
                    [*hacking, "Network", "Research"],
                    categories=["hacking"],
                    include_neighbors=True,
                )
                ids = {n["name"]: n["id"] for n in expanded["nodes"]}
                self.assertCountEqual(expanded["external_node_ids"], [ids["Network"], ids["Research"]])
                self.assertTrue(all("ports" not in n for n in expanded["nodes"]))
                detailed = await read(
                    "get_graph", categories=["hacking"], include_ports=True, include_neighbors=True
                )
                self.assertEqual(detailed["connections"], expanded["connections"])
                self.assertCountEqual(detailed["external_node_ids"], expanded["external_node_ids"])
                for node in detailed["nodes"]:
                    if node["id"] in detailed["external_node_ids"]:
                        self.assertNotIn("ports", node)
                    else:
                        self.assertEqual(node, await read("get_node", node_id=node["id"]))
                framed = await read(
                    "get_graph", group_ids=[a["id"]], categories=["hacking"], include_ports=True
                )
                (hack,) = framed["nodes"]
                self.assertEqual(hack["name"], "Hack")
                self.assertEqual(hack["ports"][0]["source"]["node_id"], ids["Network"])
                self.assertEqual(framed["connections"], [])
                edges = [
                    {
                        "from": {"node_id": ids[left], "port_id": "out"},
                        "to": {"node_id": ids[right], "port_id": "in"},
                    }
                    for left, right in [("Network", "Hack"), ("Hack", "Research")]
                ]
                self.assertCountEqual(expanded["connections"], edges)
                combined = await graph_names([*hacking, "Research"], categories=["hacking", "research"])
                self.assertEqual(combined["connections"], [edges[1]])
                await graph_names([], categories=["factory"])
                await graph_names(["Unknown"], categories=["uncategorized"])
                await graph_names(["Modded"], categories=["mod_power"])
                await graph_names(["Network", "Hack"], group_ids=[a["id"]])
                await graph_names(hacking, group_ids=[a["id"], b["id"]], categories=["hacking"])
                await stage(project, "move")
                await graph_names([], group_ids=[a["id"]], categories=["hacking"])
                await stage(project, "delete_frame")
                for params, code in [
                    ({"group_ids": [a["id"]]}, "group_not_found"),
                    ({"categories": ["typo"]}, "unknown_category"),
                    ({"categories": []}, "bad_request"),
                    ({"group_ids": []}, "bad_request"),
                    ({"include_neighbors": True}, "bad_request"),
                    ({"include_ports": True}, "bad_request"),
                ]:
                    error = await client.call_tool("get_graph", params)
                    self.assertTrue(error.is_error)
                    self.assertIn(code, error.content[0].text)
                    self.assertIn("list_groups", error.content[0].text)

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
                self.assertEqual(initial, {"enabled": False, "port": str(initial_port), "error": ""})
                details = await stage(project, "panel_diagnostics")
                mod_info = project / "mods-unpacked/EgorFedorov-UploadLabsMCP/manifest.json"
                self.assertIn(json.loads(mod_info.read_text())["version_number"], details["title"])
                self.assertEqual(details["doctor"], "Choose Prepare local client first.")
                manual = await stage(project, "manual_copy")
                self.assertEqual(
                    manual, {"selected": True, "editable": False, "visible": True, "bounded": True}
                )
                prefs_path = project / ROAMING / "Upload Labs/upload-labs-mcp.json"
                self.assertEqual(Path(details["path"]).resolve(), prefs_path.resolve())
                self.assertEqual(details["activity"], "Last request: none")
                self.assertEqual(await status(), "offline")
                self.assertTrue((await stage(project, "on"))["enabled"])
                reader, writer = await asyncio.open_connection("127.0.0.1", initial_port)
                try:
                    writer.write(b'{"protocol":"upload-labs/1","method":"not_a_method"}\n')
                    await writer.drain()
                    self.assertEqual(json.loads(await reader.readline())["error"]["code"], "unknown_method")
                finally:
                    writer.close()
                    await writer.wait_closed()
                await asyncio.sleep(1.05)
                self.assertEqual(
                    (await stage(project, "panel_diagnostics"))["activity"], "Last request: none"
                )
                self.assertEqual(await status(), "loading")
                async with asyncio.timeout(4):
                    while (await stage(project, "panel_diagnostics"))["activity"] == "Last request: none":
                        await asyncio.sleep(0.1)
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
                        self.assertEqual(rejected["port"], str(initial_port))
                        self.assertEqual(await status(), "loading")
                # A directory at the settings filename prevents the atomic replacement on both platforms.
                backup = prefs_path.with_suffix(".backup")
                prefs_path.rename(backup)
                prefs_path.mkdir()
                try:
                    rejected = await stage(project, f"apply {free_port()}")
                    self.assertIn("Could not save MCP settings", rejected["error"])
                    self.assertEqual(rejected["port"], str(initial_port))
                    self.assertTrue(rejected["enabled"])
                finally:
                    prefs_path.rmdir()
                    backup.rename(prefs_path)
                self.assertEqual(await status(), "loading")
                new_port = free_port()
                changed = await stage(project, f"enter {new_port}")
                self.assertEqual(
                    (await stage(project, "panel_diagnostics"))["activity"], "Last request: none"
                )
                self.assertEqual(changed["error"], "")
                self.assertEqual(await status(), "loading")
                with self.assertRaises(ConnectionRefusedError):
                    await asyncio.open_connection("127.0.0.1", initial_port)

            with run_game(project, initial_port):
                saved = await stage(project, "inspect")
                self.assertEqual(saved, {"enabled": True, "port": str(new_port), "error": ""})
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
                offline = (await client.call_tool("get_status")).structured_content
                self.assertEqual(offline["status"], "offline")
                self.assertEqual(offline["reason"], "disabled")
                self.assertIsNone(offline["supports_graph_filters"])
                self.assertEqual((await stage(project, f"apply {initial_port}"))["error"], "")
                with self.assertRaises(ConnectionRefusedError):
                    await asyncio.open_connection("127.0.0.1", initial_port)

            with run_game(project, new_port):
                saved = await stage(project, "inspect")
                self.assertEqual(saved, {"enabled": False, "port": str(initial_port), "error": ""})
                self.assertEqual(await status(), "offline")


class BridgeConnection(unittest.IsolatedAsyncioTestCase):
    async def test_connected_silent_bridge_times_out_instead_of_reporting_offline(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        received = asyncio.Event()

        async def stall(reader, writer):
            try:
                if await reader.readline():
                    received.set()
                await reader.read()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(stall, "127.0.0.1", 0)
        async with server, client_for(project, server.sockets[0].getsockname()[1]) as client:
            async with asyncio.timeout(15):
                reply = await client.call_tool("get_status")
            self.assertTrue(received.is_set())
            self.assertTrue(reply.is_error, reply.content)
            self.assertEqual(reply.structured_content["error"]["code"], "timeout")


class LegacyBridge(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_mod_never_serves_a_full_graph_for_a_filter(self):
        methods = []

        async def respond(reader, writer):
            try:
                method = json.loads(await reader.readline())["method"]
                methods.append(method)
                if method == "get_status":
                    reply = {"result": {"status": "ready", "game_version": "3.0.16"}}
                elif method == "get_graph":
                    reply = {"result": {"nodes": [], "connections": []}}
                else:
                    reply = {"error": {"code": "unknown_method", "message": "Unknown bridge method."}}
                writer.write(json.dumps({"protocol": "upload-labs/1", **reply}).encode() + b"\n")
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        server = await asyncio.start_server(respond, "127.0.0.1", 0)
        async with server, client_for(project, server.sockets[0].getsockname()[1]) as client:
            status = (await client.call_tool("get_status")).structured_content
            self.assertIsNone(status["mod_version"])
            self.assertFalse(status["supports_graph_filters"])
            self.assertFalse((await client.call_tool("get_graph")).is_error)
            for name, args in [("list_groups", {}), ("get_graph", {"categories": ["hacking"]})]:
                error = await client.call_tool(name, args)
                self.assertTrue(error.is_error)
                self.assertIn("upgrade_required", error.content[0].text)
            detailed = await client.call_tool("get_graph", {"categories": ["hacking"], "include_ports": True})
            self.assertTrue(detailed.is_error)
            self.assertIn("get_detailed_graph", detailed.content[0].text)
            self.assertIn("same build", detailed.content[0].text)
            page = await client.call_tool("get_graph_page")
            self.assertTrue(page.is_error)
            self.assertIn("get_graph_page", page.content[0].text)
            self.assertIn("same build", page.content[0].text)
        self.assertEqual(
            methods,
            [
                "get_status",
                "get_graph",
                "list_groups",
                "get_filtered_graph",
                "get_detailed_graph",
                "get_graph_page",
            ],
        )
