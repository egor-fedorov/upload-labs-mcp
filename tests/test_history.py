import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from upload_labs_mcp.contracts import DomainError
from upload_labs_mcp.history import History, PAGE_LIMIT, wire_size
from upload_labs_mcp.observation import Observations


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


class HistoryTests(unittest.TestCase):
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


class WatchTests(unittest.IsolatedAsyncioTestCase):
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
