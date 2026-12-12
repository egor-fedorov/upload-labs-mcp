import asyncio
import json
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from test_integration import client_for, free_port, prepare_game, run_game, stage


def edge_key(edge):
    return tuple((edge[side]["node_id"], edge[side]["port_id"]) for side in ("from", "to"))


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4")
class GraphPages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(self.project)
        self.port = free_port()
        self.enterContext(run_game(self.project, self.port))
        await stage(self.project, "on")
        await stage(self.project, "empty")

    async def read(self, name, **args):
        result = await self.client.call_tool(name, args)
        self.assertFalse(result.is_error, result.content)
        return result.structured_content

    async def page(self, **args):
        result = await self.client.call_tool("get_graph_page", args)
        self.assertFalse(result.is_error, result.content)
        payload = result.content[0].text
        self.assertLessEqual(len(payload.encode()), 16384)
        self.assertEqual(json.loads(payload), result.structured_content)
        return result.structured_content

    async def collect(self, page):
        records = list(page["records"])
        seen = set()
        while cursor := page["next_cursor"]:
            self.assertNotIn(cursor, seen)
            seen.add(cursor)
            page = await self.page(cursor=cursor)
            records.extend(page["records"])
        return records

    async def fails(self, code, **args):
        result = await self.client.call_tool("get_graph_page", args)
        self.assertTrue(result.is_error)
        self.assertIn(code, result.content[0].text)

    def compare(self, records, graph):
        # Compare collections independently of page and traversal order.
        nodes = {}
        ports = {}
        edges = []
        targets = {}
        external = []
        for item in records:
            rec = item.copy()
            kind = rec.pop("kind")
            if kind in {"node", "external_node"}:
                self.assertNotIn(rec["id"], nodes)
                nodes[rec["id"]] = rec
                if kind == "external_node":
                    external.append(rec["id"])
            elif kind == "port":
                key = (rec.pop("node_id"), rec["id"])
                self.assertNotIn(key, ports)
                ports[key] = rec
            else:
                self.assertIn(kind, {"connection", "port_target"})
                src, dst = edge_key(rec)
                targets.setdefault(src, []).append(dst)
                if kind == "connection":
                    edges.append((src, dst))
        self.assertCountEqual(external, graph.get("external_node_ids", []))
        self.assertEqual(Counter(edges), Counter(map(edge_key, graph["connections"])))
        for original in graph["nodes"]:
            node = original.copy()
            for entry in node.pop("ports", []):
                port = entry.copy()
                key = (node["id"], port["id"])
                self.assertCountEqual(
                    targets.get(key, []), [(t["node_id"], t["port_id"]) for t in port.pop("targets")]
                )
                self.assertEqual(ports.pop(key), port)
            self.assertEqual(nodes.pop(node["id"]), node)
        self.assertFalse(nodes)
        self.assertFalse(ports)

    async def test_match_graph(self):
        async with client_for(self.project, self.port) as self.client:
            self.assertTrue((await self.read("get_status"))["supports_graph_pages"])
            await stage(self.project, "scopes")
            group = (await self.read("list_groups"))["node_groups"][0]["id"]
            for args in [
                {},
                {"categories": ["factory"]},
                {"categories": ["hacking"], "include_ports": True},
                {"group_ids": [group], "include_neighbors": True, "include_ports": True},
                {"categories": ["mod_power", "hacking"], "include_neighbors": True},
            ]:
                self.compare(
                    await self.collect(await self.page(**args)), await self.read("get_graph", **args)
                )
            await stage(self.project, "long_name")
            await self.fails("record_too_large", categories=["utility"])
            await self.fails("unknown_category", categories=["typo"])

    async def test_thousand_nodes(self):
        async with client_for(self.project, self.port) as self.client:
            await stage(self.project, "ring")
            args = {"categories": ["uncategorized"], "include_ports": True}
            detailed, compact = await asyncio.gather(self.page(**args), self.page())
            self.assertNotEqual(detailed["next_cursor"], compact["next_cursor"])
            self.assertTrue(detailed["next_cursor"] and compact["next_cursor"])
            details, summaries = await asyncio.gather(self.collect(detailed), self.collect(compact))
            self.compare(details, await self.read("get_graph", **args))
            self.compare(summaries, await self.read("get_graph"))

    async def test_fanout_live_membership_and_retries(self):
        async with client_for(self.project, self.port) as self.client:
            await stage(self.project, "hub")
            first = await self.page(include_ports=True)
            cursor = first["next_cursor"]
            await self.fails("bad_request", cursor=cursor, include_ports=False)
            second = await self.page(cursor=cursor)
            self.assertEqual(await self.page(cursor=cursor), second)
            await stage(self.project, "mutate_hub")
            records = first["records"] + second["records"]
            last_input = cursor
            while next_cursor := second["next_cursor"]:
                last_input = next_cursor
                second = await self.page(cursor=next_cursor)
                records.extend(second["records"])
            self.assertEqual(await self.page(cursor=last_input), second)
            nodes = {r["name"]: r for r in records if r["kind"] == "node"}
            self.assertEqual(len(nodes), 1000)
            self.assertTrue(nodes["Leaf999"]["paused"])
            self.assertNotIn("LateArrival", nodes)
            self.assertNotIn("Leaf998", nodes)
            edges = [edge_key(r) for r in records if r["kind"] == "connection"]
            self.assertEqual(len(edges), 1000)
            self.assertEqual(len(set(edges)), 1000)
            await self.fails("cursor_expired", cursor=cursor)

    async def test_expiry_and_desktop_change(self):
        async with client_for(self.project, self.port) as self.client:
            await stage(self.project, "hub")
            cursor = (await self.page())["next_cursor"]
            await stage(self.project, "reboot")
            await self.fails("cursor_expired", cursor=cursor)
            await self.fails("scene_loading")
            await stage(self.project, "desktop_ready")
            await self.fails("cursor_expired", cursor=cursor)
            cursor = (await self.page())["next_cursor"]
            await stage(self.project, "expire")
            await self.fails("cursor_expired", cursor=cursor)
            cursor = (await self.page())["next_cursor"]
            await stage(self.project, "empty")
            await self.fails("cursor_expired", cursor=cursor)
            self.assertEqual(await self.page(), {"records": [], "next_cursor": None})

    async def test_capacity_and_restart(self):
        async with client_for(self.project, self.port) as self.client:
            await stage(self.project, "ring")
            active = []
            for _ in range(32):
                active.append((await self.page())["next_cursor"])
            self.assertEqual(len(set(active)), 32)
            await self.fails("page_busy")
            self.assertIsNone((await self.page(categories=["factory"]))["next_cursor"])
            self.assertTrue((await self.page(cursor=active[0]))["records"])
            await stage(self.project, "off")
            await stage(self.project, "on")
            await self.fails("cursor_expired", cursor=active[-1])
            self.assertTrue((await self.page())["next_cursor"])
