"""Exercise the timer boundary and typed game adapter through the real loopback transport."""

import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_integration import free_port, prepare_game, run_game, stage

from upload_labs_mcp.transport import WireError, request_at


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4")
class TickAdapter(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(self.project)
        self.port = free_port()
        self.enterContext(run_game(self.project, self.port))
        await stage(self.project, "on")
        await stage(self.project, "empty")

    async def capture(self, **args):
        return await request_at(self.port, "capture_snapshot", **args)

    async def test_disable_discards_queued_reads_before_rebind(self):
        await stage(self.project, "hold_captures")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            writer.write(b'{"protocol":"upload-labs/1","method":"capture_snapshot"}\n')
            await writer.drain()
            await stage(self.project, "await_one_request")
            await stage(self.project, "off")
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        finally:
            writer.close()
            await writer.wait_closed()
        await stage(self.project, "resume_captures")
        await stage(self.project, "on")
        self.assertEqual((await self.capture())["phase"], "post_tick")

    async def test_boundary_and_context(self):
        await stage(self.project, "tick_pair")
        first, second = await asyncio.gather(self.capture(), self.capture())
        for sample in (first, second):
            as_ticks = [n["ports"][0]["count"] for n in sample["nodes"]]
            self.assertEqual(len(as_ticks), 2)
            self.assertEqual(as_ticks[0], as_ticks[1])
            self.assertGreater(as_ticks[0], 0)
            self.assertAlmostEqual(as_ticks[0] * 0.05, sample["sim_time"])
            self.assertEqual(sample["time_multiplier"], 1.0)
            self.assertGreaterEqual(sample["serialize_us"], 0)
            self.assertEqual(sample["phase"], "post_tick")
        later = await self.capture()
        self.assertGreater(later["tick"], first["tick"])
        await stage(self.project, "empty")
        changed = await self.capture()
        self.assertNotEqual(changed["desktop_id"], first["desktop_id"])
        self.assertEqual(changed["session_id"], first["session_id"])
        await stage(self.project, "reboot")
        with self.assertRaisesRegex(WireError, "scene_loading"):
            await self.capture()
        await stage(self.project, "desktop_ready")
        self.assertNotEqual((await self.capture())["desktop_id"], changed["desktop_id"])
        await stage(self.project, "off")
        await stage(self.project, "on")
        self.assertNotEqual((await self.capture())["session_id"], first["session_id"])

    async def test_measurements_and_provenance(self):
        await stage(self.project, "recipe")
        nodes = {n["name"]: n for n in (await self.capture())["nodes"]}
        (port,) = nodes["Crafter"]["ports"]
        self.assertEqual(port["role"], "process_input")
        self.assertEqual(port["metrics"]["count"], {"unit": "text", "state": "observed", "kind": "stock"})
        self.assertEqual(port["metrics"]["production"]["state"], "unavailable")
        self.assertEqual(port["metrics"]["required"]["unit"], "text")
        self.assertEqual(nodes["Processor"]["upgrade"]["next_base_speed"], 1024)
        await stage(self.project, "rare_numbers")
        rare = (await self.capture(node_ids=[nodes["Crafter"]["id"]]))["nodes"][0]["ports"][0]
        self.assertIsNone(rare["count"])
        self.assertEqual(rare["metrics"]["count"]["exact"], "9007199254740993")
        self.assertEqual(rare["metrics"]["production"]["state"], "non_finite")
        await stage(self.project, "branch")
        sample = await self.capture(detail="detailed")
        port = next(n["ports"][0] for n in sample["nodes"] if n["name"] == "Source")
        self.assertEqual(port["metrics"]["required"]["state"], "unsupported")
        self.assertEqual(
            (await request_at(self.port, "get_resource_info", resource_id="text"))["name"], "Text"
        )
        await stage(self.project, "invalid_ports")
        with self.assertRaisesRegex(WireError, "adapter_incompatible"):
            await self.capture()

    async def test_selection_bounds_and_compatibility(self):
        await stage(self.project, "scopes")
        sample = await self.capture(categories=["hacking"], include_neighbors=True)
        members = {n["id"]: n["name"] for n in sample["nodes"]}
        self.assertEqual(set(members.values()), {"Network", "Research", "Hack", "Isolated"})
        self.assertEqual({members[i] for i in sample["external_node_ids"]}, {"Network", "Research"})
        self.assertTrue(any(g["members"] for g in sample["groups"]))
        hack = next(id_ for id_, name in members.items() if name == "Hack")
        local = await self.capture(node_ids=[hack], radius=1, detail="compact")
        self.assertEqual({n["name"] for n in local["nodes"]}, {"Hack", "Network", "Research"})
        self.assertTrue(all("ports" not in n for n in local["nodes"]))
        with self.assertRaisesRegex(WireError, "node_not_found"):
            await self.capture(node_ids=["0"])
        await stage(self.project, "ring")
        with self.assertRaisesRegex(WireError, "capture_budget_exceeded"):
            await self.capture()
        await stage(self.project, "deferred_writer")
        self.assertIn("deferred", (await request_at(self.port, "get_status"))["adapter_message"])
        for budget in ("normal", "extended"):
            with self.subTest(budget=budget), self.assertRaisesRegex(WireError, "consistency_unavailable"):
                await self.capture(detail="compact", budget=budget)
        await stage(self.project, "timer_off")
        with self.assertRaisesRegex(WireError, "consistency_unavailable"):
            await self.capture()

    async def test_nested_and_requested_frame_membership(self):
        await stage(self.project, "nested_frames")
        all_nodes = await self.capture(budget="extended")
        names = {node["id"]: node["name"] for node in all_nodes["nodes"]}
        frames = {group["name"]: group for group in all_nodes["groups"]}
        self.assertEqual(frames["Vacant"]["members"], [])
        self.assertIn(frames["FrameA"]["id"], frames["Outer"]["members"])
        self.assertNotIn(frames["Outer"]["id"], frames["Outer"]["members"])
        ids = [frames[key]["id"] for key in ("FrameA", "FrameB", "Vacant")]
        selected = await self.capture(
            group_ids=ids, categories=["hacking"], include_neighbors=True, budget="extended"
        )
        self.assertEqual({names[key] for key in selected["external_node_ids"]}, {"Network", "Research"})
        self.assertEqual(
            {g["name"]: {names[i] for i in g["members"]} for g in selected["groups"]},
            {
                "FrameA": {"Hack"},
                "FrameB": {"Hack", "Isolated"},
                "Outer": {"Hack", "Isolated"},
                "Vacant": set(),
            },
        )
        await stage(self.project, "selection_counts")
        counts = json.loads((self.project / "selection_counts.json").read_text())
        self.assertEqual(counts, {"FrameA": 2, "FrameB": 2})
        empty = await self.capture(categories=["factory"])
        self.assertEqual((empty["nodes"], empty["groups"], empty["connections"]), ([], [], []))
        with self.assertRaisesRegex(WireError, "group_not_found"):
            await self.capture(group_ids=["0"], categories=["factory"])

    async def test_reboot_replacement_and_pending_capture(self):
        await stage(self.project, "branch")
        old = await self.capture()
        await stage(self.project, "reboot")
        await asyncio.sleep(0.12)
        with self.assertRaisesRegex(WireError, "scene_loading"):
            await self.capture()
        await stage(self.project, "menu")
        with self.assertRaisesRegex(WireError, "scene_loading"):
            await self.capture()
        await stage(self.project, "empty")
        async with asyncio.timeout(3):
            while not (await request_at(self.port, "get_status"))["supports_snapshots"]:
                await asyncio.sleep(0.02)
        new = await self.capture()
        self.assertNotEqual(new["desktop_id"], old["desktop_id"])
        with self.assertRaisesRegex(WireError, "node_not_found"):
            await self.capture(node_ids=[old["nodes"][0]["id"]])
        await stage(self.project, "replace_on_capture")
        with self.assertRaisesRegex(WireError, "stale_session"):
            await self.capture()
        self.assertNotEqual((await self.capture())["desktop_id"], new["desktop_id"])

    async def test_unverified_timer_status(self):
        for stage_name, message in (("timer_off", "stopped"), ("extra_timer_listener", "stock post-tick")):
            with self.subTest(stage=stage_name):
                await stage(self.project, stage_name)
                report = await request_at(self.port, "get_status")
                self.assertEqual(report["adapter_state"], "consistency_unavailable")
                self.assertFalse(report["supports_snapshots"])
                self.assertIn(message, report["adapter_message"])
                with self.assertRaisesRegex(WireError, "consistency_unavailable"):
                    await self.capture()

    async def test_unverified_version_keeps_live_readers(self):
        await stage(self.project, "branch")
        await stage(self.project, "unverified_game")
        status = await request_at(self.port, "get_status")
        self.assertEqual(status["adapter_state"], "adapter_incompatible")
        self.assertEqual((status["expected_game_version"], status["game_version"]), ("3.0.16", "3.0.17"))
        self.assertFalse(status["supports_snapshots"])
        self.assertIn("get_graph", status["adapter_message"])
        with self.assertRaisesRegex(WireError, "3.0.16.*3.0.17"):
            await self.capture()
        graph = await request_at(self.port, "get_graph")
        self.assertTrue(graph["nodes"])
        node_id = graph["nodes"][0]["id"]
        self.assertEqual((await request_at(self.port, "get_node", node_id=node_id))["id"], node_id)
        self.assertTrue((await request_at(self.port, "list_groups"))["categories"])

    async def test_malformed_mod_fields(self):
        for defect in ("invalid_paused", "invalid_input", "invalid_output", "undeclared_output"):
            with self.subTest(defect=defect):
                await stage(self.project, "empty")
                await stage(self.project, "branch")
                await stage(self.project, defect)
                with self.assertRaisesRegex(WireError, "adapter_incompatible"):
                    await self.capture()

    async def test_repeated_endpoint_respects_encoded_limit(self):
        await stage(self.project, "repeated_endpoint")
        with self.assertRaisesRegex(WireError, "snapshot_too_large.*before serialization"):
            await self.capture(detail="compact", budget="extended")
        # A conservative initial estimate must still admit data whose UTF-8 fits.
        await stage(self.project, "shorter_endpoint")
        graph = await self.capture(detail="compact", budget="extended")
        self.assertEqual(len(graph["connections"]), 128)
        self.assertEqual(graph["connections"][0]["from"]["port_id"], "猫" * 12000)
