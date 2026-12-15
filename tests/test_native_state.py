"""Parity of the shared Godot store in fresh processes, with schema-1 disk fixtures."""

import copy
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from zipfile import ZipFile

from graph_fixtures import broken_wires, detailed, wired
from support import GODOT

ROOT = Path(__file__).resolve().parents[1]


class NativeStateTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = self.home / "project"
        self.project.mkdir()
        (self.project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="State"\n')
        if archive := os.environ.get("UPLOAD_LABS_TEST_MOD_ZIP"):
            with ZipFile(archive) as source:
                source.extractall(self.project)
        else:
            shutil.copytree(ROOT / "mods-unpacked", self.project / "mods-unpacked")
        shutil.copy(ROOT / "tests/native_state.gd", self.project)
        self.primary = self.home / "native"
        self.legacy = self.home / "legacy/snapshots"
        self.legacy.mkdir(parents=True)
        self.env = {**os.environ, "XDG_DATA_HOME": str(self.home / "data"), "APPDATA": str(self.home)}

    def command(self, mode, *args):
        return [
            GODOT,
            "--headless",
            "--no-header",
            "--path",
            str(self.project),
            "--script",
            "res://native_state.gd",
            "--",
            mode,
            str(self.primary),
            str(self.legacy),
            *map(str, args),
        ]

    def check_run(self, mode, *args):
        proc = subprocess.run(
            self.command(mode, *args), capture_output=True, encoding="utf-8", env=self.env, timeout=30
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("SCRIPT ERROR", proc.stderr)
        self.assertIn('{"failures":[]}', proc.stdout)
        return proc.stdout.splitlines()

    def test_abandoned_http_delivery_rolls_back_only_fresh_handles(self):
        self.check_run("delivery")

    def test_exact_metrics_and_parallel_endpoints_in_legacy_only_directory(self):
        graph = wired()
        graph["connections"].append(graph["connections"][0])
        graph["nodes"][0]["ports"][0]["targets"] *= 2
        graph["nodes"][0]["ports"][0]["direction"] = "bidirectional"
        docs = [copy.deepcopy(graph)]
        graph["external_node_ids"] = ["b"]
        del graph["nodes"][1]["ports"]
        docs.append(copy.deepcopy(graph))
        graph["scope"] = {"detail": "compact"}
        del graph["nodes"][0]["ports"]
        docs.append(graph)
        docs.extend(
            detailed(None, {"state": "exact_integer", "exact": str(value), "unit": None})
            for value in (-(2**63), 2**63 - 1)
        )
        docs.extend(
            detailed(value, {"state": "observed", "unit": None, "future_label": "future value"})
            for value in (0, 2**53 - 1, 1e308, 1e-300)
        )
        for index, doc in enumerate(docs):
            (self.legacy / f"{index:032x}.json").write_bytes(json.dumps(doc).encode())
        self.check_run("legacy_only", len(docs))
        self.assertEqual(len(list(self.legacy.iterdir())), len(docs))

    def test_owner_lifetime_transactions_and_sampled_evidence(self):
        self.check_run("runtime")

    def test_legacy_replay_validation_search_and_export(self):
        doc = {
            "schema_version": 1,
            "session_id": "game",
            "desktop_id": "desk",
            "tick": 9007199254740993,
            "monotonic_ms": 120,
            "captured_at": "2026-07-01T22:15:12.123456+03:00",
            "game_version": "3.0.16",
            "scope": {},
            "phase": "post_tick",
            "nodes": [],
            "connections": [],
            "external_node_ids": [],
            "groups": [],
        }

        def write_legacy(index, name):
            key = f"{index + 1000:032x}"
            (self.legacy / f"{key}.json").write_bytes(json.dumps(doc).encode())
            (self.legacy / f"{key}.meta").write_bytes(
                json.dumps(dict(name=name, captured_at=doc["captured_at"])).encode()
            )
            return key

        saved = {"archive_id": write_legacy(0, "Old save")}
        for i in range(72):
            write_legacy(i + 1, f"Page {i} " + "界" * 115)
        invalid = []

        def fixture(data):
            key = f"{len(invalid):032x}"
            invalid.append(key)
            file = self.legacy / f"{key}.json"
            if data is not None:
                file.write_bytes(data)
            return file

        for damaged in [
            *broken_wires(),
            {**doc, "schema_version": True},
            {**doc, "extension": 10**400},
            {**doc, "extension": "\ud800"},
            detailed(0, {"state": "observed", "unit": None, "value": 700}),
            {**doc, "schema_version": 1.0},
            {**doc, "captured_at": "2026-02-31T12:00:00Z"},
            {**doc, "scope": {"radius": 4}},
            {**doc, "groups": [{"id": "z", "name": "", "members": ["missing"]}]},
            {**doc, "external_node_ids": ["unknown"]},
            {**doc, "nodes": [{"id": "empty", "name": "", "type": "x"}]},
        ]:
            fixture(json.dumps(damaged).encode())
        node: dict = {
            "id": "n",
            "type": "processor",
            "name": "Node",
            "ports": [
                {
                    "id": "a",
                    "name": "",
                    "direction": "input",
                    "resource": None,
                    "source": None,
                    "targets": [],
                    "count": None,
                    "production": None,
                    "required": None,
                    "metrics": {
                        k: {"state": "unavailable", "unit": None} for k in ("count", "production", "required")
                    },
                }
            ],
        }
        for exact in ["099", "-0", "9223372036854775808", "00000000000000000001"]:
            bad = copy.deepcopy(node)
            bad["ports"][0]["metrics"]["count"].update(state="exact_integer", exact=exact)
            fixture(json.dumps({**doc, "nodes": [bad]}).encode())
        bad = copy.deepcopy(node)
        bad["ports"][0]["count"] = 9007199254740993
        bad["ports"][0]["metrics"]["count"]["state"] = "observed"
        fixture(json.dumps({**doc, "nodes": [bad]}).encode())
        for data in [b"{}", b'{"value":1e9999}', b'{"x":[1,]}', b"[" * 200, b"x" * (8 * 1024**2 + 1)]:
            fixture(data)
        if os.name == "posix":
            fixture(None).symlink_to(self.legacy / (saved["archive_id"] + ".json"))
            os.mkfifo(fixture(None))

        lines = self.check_run("archives", saved["archive_id"], ",".join(invalid), "e" * 32)
        exported = next(line.split()[1] for line in lines if line.startswith("EXPORTED "))
        self.assertEqual(json.loads((self.primary / f"{exported}.json").read_bytes()), doc)
        self.assertEqual(json.loads((self.legacy / (saved["archive_id"] + ".json")).read_bytes()), doc)

    def test_two_native_processes_enforce_one_archive_quota(self):
        markers = [self.home / f"ready-{i}" for i in range(2)]
        processes = [
            subprocess.Popen(
                self.command("race", marker), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env
            )
            for marker in markers
        ]
        try:
            until = time.monotonic() + 10
            while not all(marker.exists() for marker in markers):
                self.assertLess(time.monotonic(), until, "Godot writers did not reach the race")
                self.assertTrue(all(proc.poll() is None for proc in processes))
                time.sleep(0.01)
            (self.home / "go").touch()
            outcomes = []
            for proc in processes:
                stdout, stderr = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 0, (stdout, stderr))
                self.assertNotIn(b"SCRIPT ERROR", stderr)
                outcomes.append(
                    next(line.split()[1] for line in stdout.splitlines() if line.startswith(b"RACE "))
                )
            self.assertCountEqual(outcomes, [b"saved", b"archive_full"])
            self.assertEqual(len(list(self.primary.glob("*.json"))), 1)
            self.assertFalse(any(self.primary.glob("*.tmp")))
            self.assertFalse((self.primary / ".native-write-lock").exists())
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate()
