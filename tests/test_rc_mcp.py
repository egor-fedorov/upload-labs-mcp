import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_integration import client_for, free_port, prepare_game, run_game, stage


@unittest.skipUnless(shutil.which("godot"), "requires Godot")
class DesktopAnalytics(unittest.IsolatedAsyncioTestCase):
    async def test_rebuild_history_and_explanation(self):
        project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare_game(project)
        port = free_port()
        with run_game(project, port):
            await stage(project, "on")
            await stage(project, "empty")
            await stage(project, "branch")
            async with client_for(project, port) as client:

                async def read(tool, **args):
                    reply = await client.call_tool(tool, args)
                    self.assertFalse(reply.is_error, reply.content)
                    self.assertEqual(reply.structured_content, json.loads(reply.content[0].text))
                    return reply.structured_content["data"]

                base = await read("snapshot")
                self.assertEqual(base["phase"], "post_tick")
                summary = await read("query_graph", snapshot_id=base["snapshot_id"])
                self.assertEqual(summary["snapshot"]["source"], "retained")
                records = (
                    await read("query_graph", mode="search", text="Source", snapshot_id=base["snapshot_id"])
                )["records"]
                node = records[0]["id"]
                local = await read("query_graph", mode="nodes", node_ids=[node])
                self.assertEqual(local["snapshot"]["node_count"], 1)
                trace = await read(
                    "query_graph",
                    mode="trace",
                    node_id=node,
                    direction="downstream",
                    snapshot_id=base["snapshot_id"],
                )
                self.assertEqual(len([r for r in trace["records"] if r["kind"] == "connection"]), 2)
                prompt = await client.get_prompt("inspect_resources", arguments={"category": "hacking"})
                self.assertIn("hacking", prompt.messages[0].content.text)
                mapping = await read("query_graph", mode="resources", snapshot_id=base["snapshot_id"])
                (resource,) = mapping["records"]
                self.assertEqual((resource["resource"], resource["internal_connections"]), ("text", 2))
                detail = await read(
                    "query_graph", mode="resources", resource="text", snapshot_id=base["snapshot_id"]
                )
                self.assertEqual(
                    {r["from"]["node_id"] for r in detail["records"] if r["kind"] == "connection"}, {node}
                )
                await stage(project, "idle_recipe")
                (machine,) = (await read("query_graph", mode="search", text="Crafter"))["records"]
                idle = await client.get_prompt("investigate_idle", arguments={"node_id": machine["id"]})
                self.assertIn(machine["id"], idle.messages[0].content.text)
                watch = await read(
                    "observe",
                    action="start",
                    scope={"node_ids": [machine["id"]]},
                    interval_seconds=0.25,
                    duration_seconds=2,
                )
                await stage(project, "disconnect")
                rebuild = await client.get_prompt("compare_rebuild", arguments={"category": "hacking"})
                self.assertIn("hacking", rebuild.messages[0].content.text)
                changes = await read("compare_snapshots", before=base["snapshot_id"])
                self.assertTrue(any(r["kind"] == "connection_removed" for r in changes["records"]))
                self.assertEqual(
                    (await read("query_graph", snapshot_id=base["snapshot_id"]))["records"],
                    summary["records"],
                )
                await asyncio.sleep(0.3)
                finished = await read("observe", action="stop", watch_id=watch["watch_id"])
                self.assertGreaterEqual(finished["samples"], 2)
                report = await read("diagnose", watch_id=watch["watch_id"])
                self.assertEqual(report["samples"], finished["samples"])
                (activity,) = (row for row in report["records"] if row["kind"] == "process_observation")
                self.assertEqual(activity["idle_samples"], report["samples"])
                (shortfall,) = (
                    row for row in report["records"] if row.get("rule") == "process_input_shortfall"
                )
                self.assertEqual(shortfall["observed_samples"], report["samples"])
                self.assertEqual(shortfall["resource"], "text")
                await stage(project, "empty")
                err = await client.call_tool("compare_snapshots", {"before": base["snapshot_id"]})
                self.assertTrue(err.is_error)
                self.assertEqual(err.structured_content["error"]["code"], "stale_session")
                archive = await read(
                    "snapshot", action="save", snapshot_id=base["snapshot_id"], name="До перестройки"
                )
                await stage(project, "off")
                reopened = await read("snapshot", action="open", archive_id=archive["archive_id"])
                offline = await read("query_graph", snapshot_id=reopened["snapshot_id"])
                self.assertEqual(offline["snapshot"]["source"], "imported")
                self.assertEqual(offline["selected_nodes"], summary["selected_nodes"])
                released = await read("snapshot", action="release", snapshot_id=base["snapshot_id"])
                self.assertTrue(released["released"])
                expired = await client.call_tool("query_graph", {"snapshot_id": base["snapshot_id"]})
                self.assertEqual(expired.structured_content["error"]["code"], "snapshot_expired")
                resources = await client.list_resources()
                self.assertIn("upload-labs://help/measurements", {str(r.uri) for r in resources.resources})
                self.assertEqual(
                    {p.name for p in (await client.list_prompts()).prompts},
                    {"compare_rebuild", "investigate_idle", "inspect_resources"},
                )
            async with client_for(project, port) as restarted:
                catalog = await restarted.call_tool("list_archives", {"query": "ПЕРЕСТРОЙ"})
                self.assertFalse(catalog.is_error, catalog.content)
                (entry,) = catalog.structured_content["data"]["records"]
                self.assertEqual(entry["archive_id"], archive["archive_id"])
                opened = await restarted.call_tool(
                    "snapshot", {"action": "open", "archive_id": entry["archive_id"]}
                )
                self.assertFalse(opened.is_error, opened.content)
                reference = opened.structured_content["data"]
                self.assertEqual(reference["source"], "imported")
                self.assertEqual(reference["session_id"], base["session_id"])
                self.assertNotEqual(reference["snapshot_id"], reopened["snapshot_id"])
                old = await restarted.call_tool("query_graph", {"snapshot_id": reopened["snapshot_id"]})
                self.assertEqual(old.structured_content["error"]["code"], "snapshot_expired")
