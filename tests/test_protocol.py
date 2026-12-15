"""Exercise both MCP stdio lifecycles at the JSON-RPC boundary of the native Godot host."""

import asyncio
import json
import os
import shutil
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

from graph_fixtures import document
from support import ROOT, stdio_command

INFO = {"name": "wire-test", "version": "1"}
MODERN = "2026-07-28"


class Wire:
    def __init__(self, process, protocol):
        self.process = process
        self.protocol = protocol
        self.seq = 0
        self.notifications = []

    async def send(self, method, params, *, notify=False):
        params = dict(params)
        if self.protocol == MODERN:
            params["_meta"] = {
                **params.get("_meta", {}),
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientInfo": INFO,
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self.seq += 1
            message["id"] = self.seq
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        await self.process.stdin.drain()
        return message.get("id")

    async def receive(self, request_id):
        async with asyncio.timeout(8):
            while raw := await self.process.stdout.readline():
                obj = json.loads(raw)
                if "method" in obj:
                    self.notifications.append(obj)
                elif obj.get("id") == request_id:
                    if "error" in obj:
                        raise AssertionError(obj)
                    return obj["result"], len(raw)
            raise AssertionError("MCP process closed stdout unexpectedly")

    async def request(self, method, params):
        return await self.receive(await self.send(method, params))

    async def tool(self, name, args=None, *, progress=None):
        params = {"name": name, "arguments": args or {}}
        if progress is not None:
            params["_meta"] = {"progressToken": progress}
        return await self.request("tools/call", params)


@asynccontextmanager
async def running_wire(protocol, settings, *, command, env):
    p = await asyncio.create_subprocess_exec(
        *command,
        env={**os.environ, "UPLOAD_LABS_MCP_SETTINGS": str(settings), **(env or {})},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=1024 * 1024,
    )
    client = Wire(p, protocol)
    try:
        if protocol == MODERN:
            negotiation, _ = await client.request("server/discover", {})
            assert MODERN in negotiation["supportedVersions"], negotiation
        else:
            negotiation, _ = await client.request(
                "initialize", {"protocolVersion": protocol, "capabilities": {}, "clientInfo": INFO}
            )
            assert negotiation["protocolVersion"] == protocol, negotiation
            await client.send("notifications/initialized", {}, notify=True)
        yield client
    finally:
        if p.returncode is None:
            assert p.stdin is not None
            p.stdin.close()
            try:
                await asyncio.wait_for(p.wait(), 4)
            except TimeoutError:
                p.kill()
                await p.wait()
                raise


def native_wire(revision, settings):
    directory = Path(settings).parent / "native-host"
    mod = Path("mods-unpacked/EgorFedorov-UploadLabsMCP/native")
    if not directory.exists():
        (directory / mod).parent.mkdir(parents=True)
        shutil.copytree(ROOT / mod, directory / mod)
        (directory / "project.godot").write_text('config_version=5\n[application]\nconfig/name="UL test"\n')
    return running_wire(
        revision,
        settings,
        command=[*stdio_command(directory), "--settings", str(settings)],
        env={"XDG_DATA_HOME": str(directory), "APPDATA": str(directory), "XDG_STATE_HOME": str(directory)},
    )


class WireTests(unittest.IsolatedAsyncioTestCase):
    revisions = ("2025-06-18", "2025-11-25", MODERN)

    @staticmethod
    def wire(revision, settings):
        return native_wire(revision, settings)

    async def asyncSetUp(self):
        self.tick = 0
        self.held = False
        self.legacy = False
        self.entered, self.cancelled = asyncio.Event(), asyncio.Event()
        self.methods = []
        self.capture_budgets = []
        server = await asyncio.start_server(self.bridge, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = root / "settings.json"
        self.settings.write_text(json.dumps({"enabled": True, "port": server.sockets[0].getsockname()[1]}))

    async def bridge(self, reader, writer):
        try:
            msg = json.loads(await reader.readline())
            name = msg["method"]
            self.methods.append(name)
            if name == "get_status":
                result = {
                    "status": "ready",
                    "mod_version": "0.5.0",
                    "game_version": "3.0.16",
                    "supports_graph_pages": True,
                }
            elif name == "get_graph_page":
                result = {"records": [], "next_cursor": None}
            elif name == "capture_snapshot" and not self.legacy:
                self.capture_budgets.append(msg["budget"])
                if self.held:
                    self.entered.set()
                    await reader.read(1)
                    self.cancelled.set()
                    return
                self.tick += 1
                result = document(self.tick)
                result["nodes"] = [
                    {
                        "id": str(i),
                        "name": 'Node "α/\\β" ' + "工" * 36 + str(i),
                        "type": "sample",
                        "category": "fixture",
                        "ports": [],
                        "paused": False,
                    }
                    for i in range(160)
                ]
            else:
                reply = {"protocol": "upload-labs/1", "error": {"code": "unknown_method", "message": name}}
                writer.write(json.dumps(reply).encode() + b"\n")
                await writer.drain()
                return
            writer.write(json.dumps({"protocol": "upload-labs/1", "result": result}).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    def payload(self, result):
        self.assertFalse(result.get("isError"), result)
        data = json.loads(result["content"][0]["text"])
        if "structuredContent" in result:
            self.assertEqual(result["structuredContent"], data)
        return data

    async def test_real_wire_pages_progress_and_text(self):
        for protocol in self.revisions:
            with self.subTest(protocol=protocol):
                async with self.wire(protocol, self.settings) as wire:
                    tools, _ = await wire.request("tools/list", {})
                    snapshot = next(t for t in tools["tools"] if t["name"] == "snapshot")
                    self.assertNotIn("ctx", snapshot["inputSchema"].get("properties", {}))
                    capture, _ = await wire.tool("snapshot", progress="tick")
                    ref = self.payload(capture)["data"]["snapshot_id"]
                    progress = [
                        n["params"] for n in wire.notifications if n["method"] == "notifications/progress"
                    ]
                    self.assertEqual(
                        [(n["progressToken"], n["progress"]) for n in progress], [("tick", 0), ("tick", 1)]
                    )
                    options = {"mode": "search", "text": "Node", "snapshot_id": ref, "max_nodes": 500}
                    ids = []
                    pages = 0
                    while True:
                        page, size = await wire.tool("query_graph", options)
                        self.assertLessEqual(size, 16 * 1024)
                        data = self.payload(page)["data"]
                        ids.extend(r["id"] for r in data["records"])
                        pages += 1
                        if data["next_cursor"] is None:
                            break
                        self.assertLess(pages, 160)
                        options = {"cursor": data["next_cursor"]}
                    self.assertGreater(pages, 1)
                    self.assertCountEqual(ids, map(str, range(160)))

    async def test_continuations_validate_original_arguments_before_capture(self):
        for protocol in (self.revisions[0], MODERN):
            async with self.wire(protocol, self.settings) as wire:
                for tool, extra in (
                    ("query_graph", {"mode": "summary"}),
                    ("compare_snapshots", {"after": None}),
                    ("diagnose", {"before": None}),
                    ("list_archives", {"query": None}),
                    ("observe", {"interval_seconds": 2}),
                ):
                    required = {"action": "read"} if tool == "observe" else {}
                    for args, code in (
                        ({"cursor": ""}, "bad_request"),
                        ({"cursor": "expired.1", **extra}, "bad_request"),
                        ({"cursor": "expired.1"}, "cursor_expired"),
                    ):
                        with self.subTest(protocol=protocol, tool=tool, args=args):
                            reply, _ = await wire.tool(tool, {**required, **args})
                            self.assertTrue(reply["isError"], reply)
                            self.assertEqual(json.loads(reply["content"][0]["text"])["error"]["code"], code)
        self.assertEqual(self.methods, [])

    async def test_manual_budgets_and_retained_handles(self):
        async with self.wire(MODERN, self.settings) as wire:
            summary = self.payload((await wire.tool("query_graph", {"capture_budget": "extended"}))[0])
            baseline = summary["data"]["snapshot"]["snapshot_id"]
            await wire.tool("diagnose", {"budget": {"money": 10}, "capture_budget": "extended"})
            compared = self.payload(
                (await wire.tool("compare_snapshots", {"before": baseline, "capture_budget": "extended"}))[0]
            )
            after = compared["data"]["after_id"]
            for name, args in (
                ("query_graph", {"snapshot_id": after, "capture_budget": "normal"}),
                ("diagnose", {"snapshot_id": baseline, "capture_budget": "extended"}),
                ("compare_snapshots", {"before": baseline, "after": after, "capture_budget": "extended"}),
                ("observe", {"action": "start", "capture_budget": "extended"}),
            ):
                reply, _ = await wire.tool(name, args)
                self.assertEqual(reply["structuredContent"]["error"]["code"], "bad_request")
            self.payload((await wire.tool("compare_snapshots", {"before": baseline, "after": after}))[0])
            self.assertEqual(self.capture_budgets, ["extended"] * 3)
            self.payload((await wire.tool("observe", {"action": "start", "max_samples": 1}))[0])
            self.assertEqual(self.capture_budgets, ["extended"] * 3 + ["normal"])

    async def test_frozen_pages_keep_evaluation_time_after_release(self):
        async with self.wire(MODERN, self.settings) as wire:
            first = self.payload((await wire.tool("query_graph", {"mode": "search"}))[0])["data"]
            ref = first["snapshot"]
            self.assertTrue(ref["evaluated_at"].endswith("Z"))
            key = ref["snapshot_id"]
            self.payload((await wire.tool("snapshot", {"action": "release", "snapshot_id": key}))[0])
            cursor = {"cursor": first["next_cursor"]}
            page = self.payload((await wire.tool("query_graph", cursor))[0])
            self.assertEqual(page["data"]["snapshot"], ref)
            self.assertEqual(page, self.payload((await wire.tool("query_graph", cursor))[0]))
            error, _ = await wire.tool("query_graph", {"snapshot_id": key})
            self.assertEqual(error["structuredContent"]["error"]["code"], "snapshot_expired")

    async def test_misplaced_selectors_fail_before_capture(self):
        async with self.wire(MODERN, self.settings) as wire:
            for name in ("get_graph", "get_graph_page", "query_graph", "snapshot", "diagnose"):
                reply, _ = await wire.tool(name, {"category": "hacking"})
                self.assertEqual(reply["structuredContent"]["error"]["code"], "bad_request")
                self.assertIn("categories", reply["structuredContent"]["error"]["hint"])
            self.assertFalse(self.methods)

    async def test_legacy_mod_keeps_pages_and_reports_upgrade(self):
        self.legacy = True
        async with self.wire("2025-11-25", self.settings) as wire:
            status = self.payload((await wire.tool("get_status"))[0])
            self.assertTrue(status["supports_graph_pages"])
            self.assertFalse(status["supports_snapshots"])
            self.assertIsNone(self.payload((await wire.tool("get_graph_page"))[0])["next_cursor"])
            failed, _ = await wire.tool("snapshot")
            self.assertTrue(failed["isError"])
            self.assertEqual(json.loads(failed["content"][0]["text"])["error"]["code"], "upgrade_required")
            self.assertEqual(self.methods, ["get_status", "get_graph_page", "capture_snapshot"])

    async def test_cancel_pending_start_and_close_active_watch(self):
        for protocol in ("2025-11-25", MODERN):
            async with self.wire(protocol, self.settings) as wire:
                self.held = True
                self.entered.clear()
                self.cancelled.clear()
                pending = await wire.send("tools/call", {"name": "observe", "arguments": {"action": "start"}})
                await asyncio.wait_for(self.entered.wait(), 3)
                await wire.send(
                    "notifications/cancelled", {"requestId": pending, "reason": "test"}, notify=True
                )
                await asyncio.wait_for(self.cancelled.wait(), 3)
                self.held = False
                started, _ = await wire.tool(
                    "observe",
                    {"action": "start", "interval_seconds": 0.25, "duration_seconds": 60, "max_samples": 60},
                )
                self.assertEqual(self.payload(started)["data"]["status"], "running")
                self.held = True
                self.entered.clear()
                self.cancelled.clear()
                await asyncio.wait_for(self.entered.wait(), 3)
                wire.process.stdin.close()
                await asyncio.wait_for(wire.process.wait(), 4)
                await asyncio.wait_for(self.cancelled.wait(), 2)
                self.assertEqual(wire.process.returncode, 0)

    async def test_cancelled_capture_writes_no_late_progress_or_reply(self):
        async with native_wire(MODERN, self.settings) as wire:
            self.held = True
            cancelled = await wire.send("tools/call", {"name": "snapshot", "_meta": {"progressToken": "a"}})
            async with asyncio.timeout(5):
                await self.entered.wait()
                first = json.loads(await wire.process.stdout.readline())
                self.assertEqual(first["params"]["progressToken"], "a")
                other = await wire.send("tools/call", {"name": "get_status"})
                await wire.send("notifications/cancelled", {"requestId": cancelled}, notify=True)
                await self.cancelled.wait()
                self.held = False
                await asyncio.sleep(0.15)
                barrier = await wire.send("ping", {})
                ids = set()
                while barrier not in ids:
                    message = json.loads(await wire.process.stdout.readline())
                    self.assertIn("result", message)
                    ids.add(message["id"])
                self.assertEqual(ids, {other, barrier})

    async def test_discovery_and_resource_errors_by_revision(self):
        async with native_wire(MODERN, self.settings) as wire:
            report, _ = await wire.request("server/discover", {})
            self.assertCountEqual(report["supportedVersions"], self.revisions)
            self.assertEqual(report["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "Upload Labs")
            wire.protocol = "2025-03-26"
            reply, _ = await wire.request(
                "initialize",
                {"protocolVersion": wire.protocol, "capabilities": {}, "clientInfo": INFO},
            )
            self.assertEqual(reply["protocolVersion"], "2025-11-25")
            for version in self.revisions:
                wire.protocol = version
                await wire.send("resources/read", {"uri": "upload-labs://unknown"})
                async with asyncio.timeout(5):
                    error = json.loads(await wire.process.stdout.readline())["error"]
                self.assertEqual(error["code"], -32602 if version == MODERN else -32002)
                self.assertEqual(error["data"]["code"], "resource_not_found")

    async def test_integral_defaults_and_numbers_round_trip(self):
        async with native_wire(MODERN, self.settings) as wire:
            listing, _ = await wire.request("tools/list", {})
            for tool in listing["tools"]:
                if tool["name"] not in {"query_graph", "observe", "snapshot"}:
                    continue
                args = {
                    k: v["default"] for k, v in tool["inputSchema"]["properties"].items() if "default" in v
                }
                for key in ("max_nodes", "max_edges", "max_depth", "max_samples", "memory_mib"):
                    if key in args:
                        self.assertIs(type(args[key]), int)
                        args[key] = float(args[key])
                if tool["name"] == "observe":
                    args["action"] = "start"
                args["scope"] = {"radius": 0.0}
                result, _ = await wire.tool(tool["name"], args)
                self.assertFalse(result["isError"], result)
            captures = len(self.methods)
            for value in (True, "50", 50.1, 1e20):
                result, _ = await wire.tool("query_graph", {"max_nodes": value})
                self.assertEqual(result["structuredContent"]["error"]["code"], "bad_request")
            self.assertEqual(len(self.methods), captures)

    async def test_all_tools_reject_unknown_fields_without_reading_the_game(self):
        for version in (MODERN, "2025-11-25"):
            async with self.wire(version, self.settings) as wire:
                catalog, _ = await wire.request("tools/list", {})
                self.assertEqual(len(catalog["tools"]), 11)
                for tool in catalog["tools"]:
                    self.assertIs(tool["inputSchema"]["additionalProperties"], False)
                    reply, _ = await wire.tool(tool["name"], {"z": None, "a": "private value"})
                    self.assertTrue(reply["isError"])
                    error = reply["structuredContent"]["error"]
                    self.assertEqual((error["code"], error["stage"]), ("bad_request", "input"))
                    self.assertIn('"a", "z"', error["hint"])
                    self.assertNotIn("private value", error["hint"])
                for tool, args, hint in (
                    ("query_graph", {"budget": "extended"}, "capture_budget"),
                    ("diagnose", {"node_id": "123"}, "scope.node_ids"),
                    ("get_graph", {"node_ids": ["123"]}, "get_node"),
                    ("snapshot", {"group_id": "123"}, "scope.group_ids"),
                    ("snapshot", {"scope": {"group_id": None}}, "schema"),
                    ("query_graph", {"mode": {}}, "mode"),
                ):
                    result, _ = await wire.tool(tool, args)
                    self.assertTrue(result["isError"])
                    self.assertIn(hint, result["structuredContent"]["error"]["hint"])
                self.assertFalse(self.methods)
