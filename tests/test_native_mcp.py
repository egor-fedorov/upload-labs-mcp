"""Client-side conformance scenarios for the shared native MCP implementation."""

import asyncio
import hashlib
import json
import os
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path

from bridge_probe import request_at
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from support import GODOT, NATIVE
from test_integration import ROAMING, free_port, prepare_game, run_game, stage

NAMES = {
    "get_status",
    "get_graph",
    "get_graph_page",
    "get_node",
    "list_groups",
    "snapshot",
    "list_archives",
    "query_graph",
    "compare_snapshots",
    "observe",
    "diagnose",
}


def post(port, body, **headers):
    with_conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        defaults = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        with_conn.request("POST", "/mcp", body, defaults | headers)
        reply = with_conn.getresponse()
        return reply.status, json.loads(data) if (data := reply.read()) else None
    finally:
        with_conn.close()


class NativeMCP(unittest.IsolatedAsyncioTestCase):
    async def test_http_negotiation_and_framing(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        self.enterContext(run_game(project, port))
        await stage(project, "on")
        await stage(project, "empty")
        body = b'{"jsonrpc":"2.0","id":9,"method":"ping"}'

        def frame(*headers):
            connection = HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                connection.putrequest("POST", "/mcp")
                connection.putheader("Content-Type", "application/json")
                connection.putheader("Accept", "text/event-stream")
                connection.putheader("Accept", "application/json")
                for name, value in headers:
                    connection.putheader(name, value)
                connection.endheaders(body)
                return connection.getresponse().status
            finally:
                connection.close()

        length = ("Content-Length", str(len(body)))
        chunked = ("Transfer-Encoding", "chunked")
        for expected, headers in (
            (200, [length]),
            (
                200,
                [
                    length,
                    ("Via", "1.1 local"),
                    ("Via", "1.1 local"),
                    ("X-Info", "1"),
                    ("X-Info", "2"),
                    ("Cache-Control", "private"),
                    ("Cache-Control", "no-store"),
                ],
            ),
            (400, [length, ("Host", f"127.0.0.1:{port}")]),
            (400, [length, ("Origin", "http://localhost"), ("Origin", "http://localhost")]),
            (400, [length, ("Mcp-Method", "ping"), ("Mcp-Method", "ping")]),
            (400, [length, chunked, chunked]),
            (411, []),
            (411, [chunked]),
            (400, [length, chunked]),
            (400, [length, length]),
            (413, [("Content-Length", "65537")]),
        ):
            self.assertEqual(await asyncio.to_thread(frame, *headers), expected)
        for origin, expected in (
            ("HTTP://LocalHost", 200),
            ("https://localhost", 403),
            ("http://127.0.0.1", 403),
            ("http://localhost.example", 403),
        ):
            code, _ = await asyncio.to_thread(
                post, port, body, Host=f"LOCALHOST:{port}", Origin=f"{origin}:{port}"
            )
            self.assertEqual(code, expected)

        def notify():
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request(
                    "POST",
                    "/mcp",
                    b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                )
                reply = conn.getresponse()
                return (
                    reply.status,
                    reply.getheader("Content-Type"),
                    reply.getheader("Content-Length"),
                    reply.read(),
                )
            finally:
                conn.close()

        self.assertEqual(await asyncio.to_thread(notify), (202, None, "0", b""))
        uri = "upload-labs://catalog/absent"
        for version in ["2025-11-25", "2026-07-28"]:
            modern = version == "2026-07-28"
            params = {"uri": uri}
            headers = {"MCP-Protocol-Version": version}
            if modern:
                params["_meta"] = {
                    "io.modelcontextprotocol/protocolVersion": version,
                    "io.modelcontextprotocol/clientInfo": {"name": "client", "version": "1"},
                    "io.modelcontextprotocol/clientCapabilities": {},
                }
                headers.update({"Mcp-Method": "resources/read", "Mcp-Name": uri})
            request = json.dumps({"jsonrpc": "2.0", "id": 12, "method": "resources/read", "params": params})
            code, reply = await asyncio.to_thread(post, port, request, **headers)
            self.assertEqual(code, 400 if modern else 200)
            self.assertEqual(reply["error"]["code"], -32602 if modern else -32002)
            self.assertEqual(reply["error"]["data"]["code"], "resource_not_found")

    async def test_shared_tick_survives_cancellation_from_another_waiter(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        self.enterContext(run_game(project, port))
        await stage(project, "on")
        await stage(project, "empty")
        await stage(project, "tick_pair")
        await stage(project, "hold_captures")

        async def send(method, params, request_id=None):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if request_id is not None:
                message["id"] = request_id
            return await asyncio.to_thread(post, port, json.dumps(message))

        arguments = {"name": "snapshot", "arguments": {}}
        async with asyncio.TaskGroup() as group:
            raw = group.create_task(request_at(port, "capture_snapshot"))
            kept = group.create_task(send("tools/call", arguments, 1))
            cancelled = group.create_task(send("tools/call", arguments, 2))
            await stage(project, "await_three_requests")
            self.assertEqual(await send("notifications/cancelled", {"requestId": 2}), (202, None))
            self.assertEqual(
                (await cancelled)[1]["result"]["structuredContent"]["error"]["code"], "cancelled"
            )
            await stage(project, "resume_captures")
        status, reply = kept.result()
        self.assertEqual(status, 200)
        reference = reply["result"]["structuredContent"]["data"]
        doc = raw.result()
        for field in ("desktop_id", "session_id", "tick", "capture_us"):
            self.assertEqual(reference[field], doc[field])
        self.assertEqual(reference["node_count"], len(doc["nodes"]))

    async def test_categories_cannot_silently_expand_to_the_desktop(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        with run_game(project, port):
            for name in ("on", "empty", "scopes"):
                await stage(project, name)
            async with Client(f"http://127.0.0.1:{port}/mcp") as client:
                for tool, args in (
                    ("get_graph", {"category": "hacking"}),
                    ("get_graph_page", {"category": "hacking"}),
                    ("query_graph", {"category": "hacking"}),
                    ("query_graph", {"categories": ["hacking"]}),
                    ("query_graph", {"mode": "summary", "target_id": "x"}),
                    ("snapshot", {"group_ids": ["x"]}),
                    ("query_graph", {"budget": "extended"}),
                    ("diagnose", {"node_id": "123"}),
                    ("get_graph", {"node_ids": ["123"]}),
                    ("snapshot", {"group_id": "123"}),
                ):
                    result = await client.call_tool(tool, args)
                    self.assertTrue(result.is_error, result)
                    error = result.structured_content["error"]
                    self.assertEqual((error["code"], error["stage"]), ("bad_request", "input"))
                live = await client.call_tool("get_graph", {"categories": ["hacking"]})
                self.assertEqual(len(live.structured_content["nodes"]), 2)
                summary = await client.call_tool("query_graph", {"scope": {"categories": ["hacking"]}})
                self.assertEqual(summary.structured_content["data"]["selected_nodes"], 2)
                search = await client.call_tool("query_graph", {"mode": "search", "category": "hacking"})
                self.assertEqual(len(search.structured_content["data"]["records"]), 2)

    async def test_disagreeing_port_evidence_blocks_analysis(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        with run_game(project, port):
            for name in ("on", "empty", "branch", "inconsistent"):
                await stage(project, name)
            async with Client(f"http://127.0.0.1:{port}/mcp") as client:
                for tool in ("snapshot", "diagnose", "query_graph"):
                    reply = await client.call_tool(tool, {})
                    self.assertTrue(reply.is_error, reply)
                    self.assertEqual(reply.structured_content["error"]["code"], "invalid_result")

    async def test_native_transports_and_persistent_archive(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        base_url = f"http://127.0.0.1:{port}/mcp"
        user_dir = project / ROAMING / "Upload Labs"
        archives = user_dir / "upload-labs-mcp/archives-v2"

        def stdio():
            params = StdioServerParameters(
                command=GODOT,
                args=[
                    "--headless",
                    "--no-header",
                    "--path",
                    str(project),
                    "--script",
                    NATIVE,
                    "--",
                    "--settings",
                    str(user_dir / "upload-labs-mcp.json"),
                    "--archives",
                    str(archives),
                ],
                env={
                    **os.environ,
                    "XDG_DATA_HOME": str(project / "helper"),
                    "XDG_STATE_HOME": str(project / "state"),
                },
            )
            return Client(stdio_client(params), read_timeout_seconds=12)

        async def read(client, tool, **args):
            reply = await client.call_tool(tool, args)
            self.assertFalse(reply.is_error, reply.content)
            self.assertEqual(reply.structured_content, json.loads(reply.content[0].text))
            return reply.structured_content

        with run_game(project, port):
            await stage(project, "on")
            await stage(project, "empty")
            await stage(project, "branch")
            url = base_url + "?client=" + "a" * 32
            async with Client(url, read_timeout_seconds=12) as client:
                self.assertEqual(client.protocol_version, "2026-07-28")
                self.assertEqual({t.name for t in (await client.list_tools()).tools}, NAMES)
                status = await read(client, "get_status")
                self.assertEqual(
                    (status["server_version"], status["status"]), (status["mod_version"], "ready")
                )
                self.assertTrue((await read(client, "list_groups"))["categories"])
                graph = await read(client, "get_graph")
                node = await read(client, "get_node", node_id=graph["nodes"][0]["id"])
                self.assertEqual(node["id"], graph["nodes"][0]["id"])
                self.assertIn("records", await read(client, "get_graph_page"))
                base = (await read(client, "snapshot", budget="extended"))["data"]
                ref = base["snapshot_id"]
                summary = (await read(client, "query_graph", snapshot_id=ref, max_nodes=50.0))["data"]
                for token in ("50", "50.0", "50e0", "50.1"):
                    raw = json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 20,
                            "method": "tools/call",
                            "params": {"name": "query_graph", "arguments": {"max_nodes": "TOKEN"}},
                        }
                    )
                    _, response = await asyncio.to_thread(post, port, raw.replace('"TOKEN"', token))
                    self.assertEqual(response["result"]["isError"], token == "50.1", response)
                self.assertEqual(summary["selected_nodes"], base["node_count"])
                report = await read(client, "diagnose", snapshot_id=ref)
                self.assertIn("records", report["data"])
                watch = (await read(client, "observe", action="start", max_samples=1))["data"]
                self.assertEqual(
                    (await read(client, "observe", action="read", watch_id=watch["watch_id"]))["data"][
                        "watch_id"
                    ],
                    watch["watch_id"],
                )
                saved = (
                    await read(client, "snapshot", action="save", snapshot_id=ref, name="Native baseline")
                )["data"]
                archive_id = saved["archive_id"]
                await stage(project, "disconnect")
                comparison = (await read(client, "compare_snapshots", before=ref, capture_budget="extended"))[
                    "data"
                ]
                self.assertEqual(comparison["before_id"], ref)
                async with Client(base_url + "?client=" + "b" * 32) as other:
                    invalid = await other.call_tool("query_graph", {"snapshot_id": ref})
                    self.assertTrue(invalid.is_error)
                prompt = await client.get_prompt("inspect_resources", arguments={"category": "hacking"})
                content = prompt.messages[0].content
                assert content.type == "text"
                self.assertIn("hacking", content.text)
            async with Client(base_url, mode="legacy") as older:
                self.assertEqual((await read(older, "get_status"))["status"], "ready")
            async with stdio() as helper:
                self.assertEqual((await read(helper, "get_status"))["status"], "ready")
            msg = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"})
            self.assertEqual(
                (await asyncio.to_thread(post, port, msg, Origin="https://invalid.example"))[0], 403
            )
            self.assertEqual(
                (await asyncio.to_thread(post, port, '{"jsonrpc":"2.0",}'))[1]["error"]["code"], -32700
            )
            self.assertEqual(
                (await asyncio.to_thread(post, port, msg, **{"MCP-Protocol-Version": "2026-07-28"}))[0], 400
            )
            await stage(project, "off")

        async with stdio() as helper:
            self.assertEqual((await read(helper, "get_status"))["status"], "offline")
            self.assertEqual({t.name for t in (await helper.list_tools()).tools}, NAMES)
            records = (await read(helper, "list_archives", query="baseline"))["data"]["records"]
            self.assertEqual([x["archive_id"] for x in records], [archive_id])
            opened = (await read(helper, "snapshot", action="open", archive_id=archive_id))["data"]
            replay = (await read(helper, "query_graph", snapshot_id=opened["snapshot_id"]))["data"]
            self.assertEqual(replay["selected_nodes"], summary["selected_nodes"])
            for resource in (await helper.list_resources()).resources:
                uri = str(resource.uri)
                if uri.startswith("skill://"):
                    text = (await helper.read_resource(uri)).contents[0].text
                    skill = Path(__file__).resolve().parents[1] / "skills" / uri.split("/")[2] / "SKILL.md"
                    self.assertEqual(
                        hashlib.sha256(text.encode()).digest(), hashlib.sha256(skill.read_bytes()).digest()
                    )
