import asyncio
import json
import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from upload_labs_mcp.contracts import DomainError
from upload_labs_mcp.history import PAGE_LIMIT, History, compact, wire_size
from upload_labs_mcp.observation import Observations
from upload_labs_mcp.service import Analytics, UploadLabsServer, register


def document(tick=1):
    return {
        "schema_version": 1,
        "session_id": "g",
        "desktop_id": "a",
        "tick": tick,
        "monotonic_ms": tick * 50,
        "game_version": "3.0.16",
        "captured_at": "2026-12-01T10:00:00Z",
        "phase": "post_tick",
        "scope": {},
        "nodes": [],
        "connections": [],
        "external_node_ids": [],
        "groups": [],
    }


def _save_under_quota(state, quota, barrier, results):
    client = History(state_dir=state)
    snapshot = client.capture(document(), "live_capture")["snapshot_id"]
    with patch("upload_labs_mcp.history.ARCHIVE_LIMIT", quota):
        barrier.wait(timeout=30)
        try:
            results.put(client.save(snapshot, "Race")["name"])
        except DomainError as exc:
            results.put(exc.code)


class HistoryTests(unittest.TestCase):
    def test_named_archives_reopen_search_and_page_offline(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        first = History(state_dir=state)
        key = first.capture(document(), "live_capture")["snapshot_id"]
        name = "До перестройки"
        ids = [first.save(key, name=name)["archive_id"] for _ in range(2)]
        directory = first.archive_dir()
        for index, archive_id in enumerate(ids, 1):
            os.utime(directory / (archive_id + ".json"), (index, index))
        legacy = "0" * 32
        (directory / (legacy + ".json")).write_text(compact(document()))
        (directory / ("f" * 32 + ".meta")).write_text("{}")
        fresh = History(state_dir=state)
        self.assertEqual(fresh.open(legacy)["name"], None)
        self.assertEqual(fresh.open(ids[1])["name"], name)
        self.assertEqual(
            [row["archive_id"] for row in fresh.archive_records("ПЕРЕСтр")["records"]], ids[::-1]
        )
        self.assertIsNone(fresh.archive_records()["records"][0]["captured_at"])
        with patch("upload_labs_mcp.history.MAX_ARCHIVE_MATCHES", 2):
            limited = fresh.archive_records()
            self.assertEqual(limited["matched"], 3)
            self.assertFalse(limited["complete"])
            self.assertIn("max_archives", limited["limits_hit"])
            self.assertEqual([r["archive_id"] for r in limited["records"]], [legacy, ids[1]])
        for _ in range(45):
            first.save(key, name="界" * 128)
        matches = fresh.archive_records("界")
        page = fresh.page(matches, tool="list_archives")
        self.assertIsNotNone(page["next_cursor"])
        seen = list(page["records"])
        while cursor := page["next_cursor"]:
            with self.assertRaisesRegex(DomainError, "tool"):
                fresh.page(cursor=cursor, tool="query_graph")
            page = fresh.page(cursor=cursor, tool="list_archives")
            seen.extend(page["records"])
            self.assertLessEqual(wire_size(page), PAGE_LIMIT)
        self.assertEqual(seen, matches["records"])

    def test_damaged_metadata_still_allows_open_and_reports_partial_search(self):
        store = History(state_dir=Path(self.enterContext(tempfile.TemporaryDirectory())))
        key = store.capture(document(), "live_capture")["snapshot_id"]
        for bad in ["", " ", "name\nline", "x" * 129, "\ud800"]:
            with self.assertRaisesRegex(DomainError, "printable"):
                store.save(key, name=bad)
        archive_id = store.save(key, "Baseline")["archive_id"]
        sidecar = store.archive_dir() / (archive_id + ".meta")
        sidecar.write_bytes(b"X" * 2500)
        self.assertIsNone(store.open(archive_id)["name"])
        partial = store.archive_records("baseline")
        self.assertEqual(partial["records"], [])
        self.assertEqual(partial["unreadable_metadata"], 1)
        self.assertFalse(partial["complete"])
        self.assertIn("unreadable_metadata", partial["limits_hit"])
        archive = sidecar.with_suffix(".json")
        archive.write_text("invalid")
        self.assertEqual(store.archive_records()["records"][0]["archive_id"], archive_id)
        with self.assertRaisesRegex(DomainError, "snapshot"):
            store.open(archive_id)

    def test_save_rollback_and_concurrent_archive_quota(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = History(state_dir=state)
        key = store.capture(document(), "live_capture")["snapshot_id"]
        with patch("upload_labs_mcp.history.Path.replace", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                store.save(key, "First")
        self.assertEqual([p.name for p in store.archive_dir().iterdir()], [".lock"])
        size = len(compact(document()).encode())
        with patch("upload_labs_mcp.history.ARCHIVE_LIMIT", size):
            with self.assertRaisesRegex(DomainError, "free archive space"):
                store.save(key, "First")
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(2)
        results = ctx.Queue()
        self.addCleanup(results.close)
        writers = [
            ctx.Process(target=_save_under_quota, args=(state, 2 * size, barrier, results)) for _ in range(2)
        ]
        for writer in writers:
            writer.start()
        try:
            for writer in writers:
                writer.join(timeout=45)
                self.assertEqual(writer.exitcode, 0)
            self.assertCountEqual([results.get(timeout=5) for _ in writers], ["Race", "archive_full"])
        finally:
            for writer in writers:
                if writer.is_alive():
                    writer.terminate()
                    writer.join()
                writer.close()
        records = store.archive_records()["records"]
        self.assertEqual(len(records), 1)
        self.assertEqual(store.open(records[0]["archive_id"])["name"], "Race")

    def test_archive_rejects_linked_files_and_lock(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = History(state_dir=state)
        key = store.capture(document(), "live_capture")["snapshot_id"]
        directory = store.archive_dir()
        directory.mkdir()
        target = state / "other.json"
        target.write_text(compact(document()))
        archive_id = "1" * 32
        try:
            (directory / (archive_id + ".json")).symlink_to(target)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Account lacks the Windows symlink privilege")
            raise
        self.assertEqual(store.archive_records()["records"], [])
        with self.assertRaises(DomainError) as invalid:
            store.open(archive_id)
        self.assertEqual(invalid.exception.code, "archive_invalid")
        (directory / ".lock").symlink_to(target)
        with self.assertRaises(OSError):
            store.save(key)
        self.assertEqual(target.read_text(), compact(document()))

    def test_persistence_expiry_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [0]
            store = History(clock=lambda: now[0], state_dir=Path(tmp))
            key = store.capture(document(), "live_capture")["snapshot_id"]
            self.assertEqual(store.reference(key)["source"], "retained")
            archive = store.save(key)["archive_id"]
            other = History(state_dir=Path(tmp))
            with self.assertRaisesRegex(DomainError, "expired"):
                other.reference(key)
            reopened = other.open(archive)
            self.assertEqual(reopened["source"], "imported")
            self.assertEqual(other.get(reopened["snapshot_id"], "snapshot")[0], document())
            now[0] += 901
            with self.assertRaisesRegex(DomainError, "expired"):
                store.reference(key)
            with self.assertRaises(DomainError):
                other.open("../anything")
            path = Path(tmp) / "snapshots" / (archive + ".json")
            for bad in (b'{"schema_version":2}', b'{"value":1e9999}'):
                path.write_bytes(bad)
                with self.assertRaises(DomainError):
                    other.open(archive)
            bad = document()
            bad["scope"] = {"radius": 99}
            path.write_text(json.dumps(bad))
            with self.assertRaises(DomainError):
                other.open(archive)

    def test_byte_pagination_retry_and_limits(self):
        h = History()
        records = [{"text": '猫\\"' * 15, "i": i} for i in range(600)]
        first = h.page({"records": records, "complete": False})
        with self.assertRaises(DomainError):
            h.page(cursor=first["next_cursor"], tool="observe")
        seen = list(first["records"])
        self.assertFalse(first["complete"])
        p = first
        while p["next_cursor"]:
            token = p["next_cursor"]
            p = h.page(cursor=token)
            self.assertEqual(p, h.page(cursor=token))
            self.assertLessEqual(wire_size(p), PAGE_LIMIT)
            seen.extend(p["records"])
        self.assertEqual(seen, records)
        with self.assertRaises(DomainError):
            h.page({"records": [{"text": "x" * 16384}]})
        with self.assertRaises(DomainError):
            History(memory_limit=100).capture(document(), "live_capture")


class AnalysisRetentionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.captures = 0

        async def bridge(method, **params):
            self.assertEqual(method, "capture_snapshot")
            self.captures += 1
            return document(self.captures + 1)

        self.api = Analytics(bridge)
        self.store = self.api.history
        self.server = UploadLabsServer("retention test", history=self.store)
        register(self.server, self.api)
        self.addAsyncCleanup(self.api.close)

    async def test_failed_comparisons_and_diagnostics_do_not_consume_quota(self):
        for tool in ("compare_snapshots", "diagnose"):
            reply = await self.server.call_tool(tool, {"before": "missing"})
            self.assertEqual(reply.structured_content["error"]["code"], "snapshot_expired")
        self.assertEqual(self.captures, 0)
        baseline = self.store.capture({**document(), "session_id": "previous"}, "imported")["snapshot_id"]
        for _ in range(17):
            for tool in ("compare_snapshots", "diagnose"):
                reply = await self.server.call_tool(tool, {"before": baseline})
                self.assertEqual(reply.structured_content["error"]["code"], "stale_session")
        self.assertEqual(self.captures, 34)
        self.assertEqual(list(self.store.entries), [baseline])

        # Force output-model validation to fail after pagination has allocated a cursor.
        bad = {"mode": "unknown", "records": [{"text": "x" * 100} for _ in range(100)]}
        with patch("upload_labs_mcp.service.analysis.query_graph_data", return_value=bad):
            reply = await self.server.call_tool("query_graph", {})
        self.assertEqual(reply.structured_content["error"]["code"], "invalid_result")
        self.assertEqual(list(self.store.entries), [baseline])

    async def test_cancel_after_capture_preserves_concurrent_success(self):
        held = asyncio.Event()

        async def progress(_ctx, completed, *_):
            if completed == 1:
                held.set()
                await asyncio.Event().wait()

        with patch("upload_labs_mcp.service.Context.report_progress", progress):
            task = asyncio.create_task(self.server.call_tool("snapshot", {}))
            try:
                await asyncio.wait_for(held.wait(), 3)
                kept = await self.server.call_tool("query_graph", {})
                kept_id = kept.structured_content["data"]["snapshot"]["snapshot_id"]
                self.assertEqual(len(self.store.entries), 2)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.assertTrue(task.cancelled())
            self.assertEqual(list(self.store.entries), [kept_id])


class WatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_deadlines_count_each_slot_once(self):
        for duration, step, cap, times, expected in (
            (1, 0.25, 4, [1.01], (1, 3)),
            (60, 2, 30, [*range(2, 56, 2), 60], (28, 2)),
            (2, 0.25, 10, [0.25, 1.5, 1.75, 2], (4, 4)),
            (2.1, 0.3, 12, [3], (1, 6)),
            (60, 1, 2, [70], (1, 1)),
            (1, 0.25, 10, [0.25, 0.5, 0.75, 1], (4, 0)),
            (1, 0.25, 10, [0.25], (1, 3)),
        ):
            now = 0
            ticks = iter(range(1, 100))

            async def sleep(_):
                nonlocal now
                now = times.pop(0)

            async def capture(scope, budget):
                nonlocal now
                if now == 0.25 and not times:
                    now = 1.5
                return document(next(ticks))

            watches = Observations(History(clock=lambda: now), capture, lambda _: {"records": []})
            with patch("upload_labs_mcp.observation.asyncio.sleep", sleep):
                key = (await watches.start({}, step, duration, cap))["watch_id"]
                await watches.tasks[key]
            for findings in (False, True):
                result = watches.report(key, findings_only=findings)
                self.assertEqual((result["samples"], result["missed"]), expected)
                self.assertEqual(result["complete"], not expected[1])
                self.assertEqual("sample_gaps" in result["limits_hit"], bool(expected[1]))

    async def test_cancel_during_start_and_shutdown(self):
        barrier = asyncio.Event()

        async def capture(scope, budget):
            self.assertEqual(budget, "normal")
            await barrier.wait()
            return document()

        history = History()
        w = Observations(history, capture, lambda d: {"records": []})
        task = asyncio.create_task(w.start({}, 0.25, 10, 5))
        await asyncio.sleep(0.01)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(history.entries)
        barrier.set()
        item = await w.start({}, 0.25, 10, 5)
        await asyncio.sleep(0)
        await w.close()
        self.assertFalse(w.tasks)
        self.assertEqual(w.report(item["watch_id"])["status"], "stopped")

    async def test_session_change_and_repeat_stop(self):
        docs = iter([document(), {**document(2), "desktop_id": "b"}])

        async def capture(scope, budget):
            return next(docs)

        w = Observations(History(), capture, lambda d: {"records": []})
        item = await w.start({}, 0.25, 2, 4)
        await asyncio.sleep(0.35)
        state = await w.stop(item["watch_id"])
        self.assertEqual(state["reason"], "stale_session")
        self.assertEqual(state, await w.stop(item["watch_id"]))

    async def test_parallel_start_reserves_capacity_before_bridge_reply(self):
        entered = asyncio.Event()

        async def capture(scope, budget):
            await entered.wait()
            return document()

        watches = Observations(History(), capture, lambda doc: {"records": []})
        tasks = [asyncio.create_task(watches.start({}, 0.25, 1, 2)) for _ in range(4)]
        await asyncio.sleep(0)
        with self.assertRaisesRegex(DomainError, "Four observations"):
            await watches.start({}, 0.25, 1, 2)
        await watches.close()
        self.assertTrue(all(task.cancelled() for task in tasks))
        self.assertFalse(watches.history.entries)

    def test_inventory_and_process_evidence_skip_unobserved_intervals(self):
        from upload_labs_mcp.observation import observed_activity

        def row(tick, count, speed=1, paused=False):
            return {
                "kind": "sample",
                "tick": tick,
                "monotonic_ms": tick * 100,
                "sim_time": tick * 0.1,
                "speed": speed,
                "states": {"A": {"processing": False, "paused": paused}},
                "metrics": [
                    {
                        "node_id": "A",
                        "port_id": "buf",
                        "resource": "file",
                        "values": {"count": count},
                        "metrics": {"count": {"state": "observed", "kind": "stock", "unit": "files"}},
                    }
                ],
            }

        result = observed_activity(
            [
                row(1, 1),
                row(2, 2),
                {"kind": "gap"},
                row(5, 9),
                row(6, 0, speed=2),
                row(7, 3, speed=2, paused=True),
                row(8, 1, speed=2),
                row(9, 0, speed=2),
            ]
        )
        activity, inventory = result
        self.assertEqual(activity["observed_samples"], 7)
        self.assertEqual(activity["paused_samples"], 1)
        self.assertEqual(activity["idle_samples"], 6)
        self.assertEqual((inventory["increased"], inventory["decreased"], inventory["unchanged"]), (1, 1, 0))

    async def test_watch_memory_limit_and_partial_report(self):
        async def capture(scope, budget):
            return document()

        history = History()
        watches = Observations(
            history,
            capture,
            lambda d: {"records": [{"kind": "finding", "evidence": {"payload": "x" * (1024 * 1024)}}]},
        )
        limited = await watches.start({}, 1, 10, 4, memory_mib=1)
        self.assertEqual(limited["reason"], "memory_limit")
        self.assertEqual(limited["samples"], 0)
        report = watches.report(limited["watch_id"], findings_only=True)
        self.assertFalse(report["complete"])
        self.assertEqual(report["limits_hit"], ["memory_limit"])
        self.assertLess(history.entries[limited["watch_id"]].size, limited["memory_limit_bytes"])
        self.assertFalse(watches.tasks)
