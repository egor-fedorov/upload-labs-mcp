"""Mount the Workshop ZIP, prepare the optional client and exercise real host pipes."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from support import GODOT

ROOT = Path(__file__).resolve().parents[1]
MOD = "mods-unpacked/EgorFedorov-UploadLabsMCP"
PACKAGE = os.environ.get("UPLOAD_LABS_TEST_MOD_ZIP")


@contextmanager
def installed_client_directory():
    path = Path(tempfile.mkdtemp(prefix="upload-labs-client-"))
    try:
        yield path
    finally:
        # Windows can briefly retain the executable mapping after process exit.
        deadline = time.monotonic() + 5
        while True:
            try:
                shutil.rmtree(path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) != 32 or time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)


class Profile:
    def __init__(self, path: Path):
        self.path = path
        self.data = path / "data"
        self.profile = self.data / "Upload Labs"
        self.env = {
            **os.environ,
            "XDG_DATA_HOME": str(self.data),
            "XDG_CONFIG_HOME": str(path / "config"),
            "XDG_CACHE_HOME": str(path / "cache"),
            "XDG_STATE_HOME": str(path / "state"),
            "APPDATA": str(self.data),
            "LOCALAPPDATA": str(path / "local"),
        }
        (path / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Upload Labs"\nconfig/use_custom_user_dir=true\n'
            'config/custom_user_dir_name="Upload Labs"\n[debug]\nfile_logging/enable_file_logging=false\n',
            encoding="utf-8",
        )
        shutil.copyfile(ROOT / "tests/packaged_client.gd", path / "install.gd")

    def install(self, package: Path, success=True) -> dict:
        binary = GODOT
        assert binary
        result = subprocess.run(
            [
                binary,
                "--headless",
                "--no-header",
                "--path",
                str(self.path),
                "--script",
                "res://install.gd",
                "--",
                str(package.resolve()),
                str(self.profile),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=45,
            env=self.env,
        )
        if result.returncode != (0 if success else 1) or "SCRIPT ERROR:" in result.stderr:
            raise AssertionError(
                f"Prepare local client failed ({result.returncode}): {result.stdout} {result.stderr}"
            )
        return json.loads(result.stdout)


class InstallerTests(unittest.TestCase):
    def test_bad_member_does_not_activate_a_partial_install_and_reprepare_verifies(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profile = Profile(path)
        archive = path / "installer-fixture.zip"
        host = "windows-x86_64" if os.name == "nt" else "linux-x86_64"
        files = {
            "bootstrap.bin": b"test launcher",
            "program.bin": b"test program",
            host + ".bin": b"stand-in binary",
            "Godot-LICENSE.txt": b"license",
            "Godot-COPYRIGHT.txt": b"copyright",
            "MCP-LICENSE.txt": b"project license",
            "launch.sh": b"test script",
        }

        def write_bundle(version, damage=False):
            files["program.bin"] = f"test program {version}".encode()
            meta = {k: {"size": len(v), "sha256": hashlib.sha256(v).hexdigest()} for k, v in files.items()}
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as out:
                for source in ("client_installer.gd", "native/client_store.gd", "native/activation.gd"):
                    out.write(ROOT / MOD / source, f"{MOD}/{source}")
                out.writestr(f"{MOD}/manifest.json", json.dumps({"version_number": version}))
                out.writestr(
                    f"{MOD}/companion/bundle.json",
                    json.dumps({"format": 1, "version": version, "files": meta}),
                )
                for name, value in files.items():
                    raw = b"?" * len(value) if damage and name == "program.bin" else value
                    out.writestr(f"{MOD}/companion/{name}", raw)

        parent = profile.profile / "upload-labs-mcp/clients"
        write_bundle("0.2.0", damage=True)
        self.assertIn("verification", profile.install(archive, success=False)["error"])
        self.assertEqual(list(parent.rglob("g-*")), [])
        write_bundle("0.2.0")
        original = profile.install(archive)
        self.assertFalse(original["already_installed"])
        self.assertTrue(profile.install(archive)["already_installed"])
        (installed,) = parent.iterdir()
        write_bundle("0.2.1", damage=True)
        self.assertIn("verification", profile.install(archive, success=False)["error"])
        self.assertEqual(list(parent.iterdir()), [installed])
        write_bundle("0.2.1")
        self.assertEqual(profile.install(archive)["config"], original["config"])
        self.assertEqual(len(list(installed.glob("g-*"))), 2)
        write_bundle("0.2.0")
        self.assertEqual(profile.install(archive)["config"], original["config"])
        newest = sorted(installed.glob("g-*"))[-1]
        self.assertEqual(newest.read_text(), hashlib.sha256(b"test program 0.2.0").hexdigest())
        (installed / "analyzer.pck").write_bytes(b"modified")
        write_bundle("0.2.0")
        self.assertIn("failed verification", profile.install(archive, success=False)["error"])


@unittest.skipUnless(PACKAGE, "set UPLOAD_LABS_TEST_MOD_ZIP for the native release gate")
class PackagedClientTests(unittest.IsolatedAsyncioTestCase):
    def test_existing_registration_follows_verified_upgrade_and_rollback(self):
        path = self.enterContext(installed_client_directory())
        profile = Profile(path)
        assert PACKAGE is not None
        original = profile.install(Path(PACKAGE))["config"]
        marker = path / "revision.gd"
        marker.write_text(
            'extends RefCounted\nfunc start(tree):\n\tprint("upgrade-test")\n\ttree.quit()\n'
            "func poll(_delta):\n\treturn false\nfunc close():\n\tpass\n",
            encoding="utf-8",
        )
        sources = path / "sources.json"
        sources.write_text(json.dumps({f"{MOD}/native/stdio_runtime.gd": str(marker)}))
        program = path / "update.pck"
        subprocess.run(
            [
                GODOT,
                "--headless",
                "--no-header",
                "--path",
                str(path),
                "--script",
                str(ROOT / "companion/pack.gd"),
                "--",
                str(sources),
                str(program),
            ],
            env=profile.env,
            check=True,
            timeout=30,
        )
        overlay = path / "update.zip"
        with ZipFile(PACKAGE) as release, ZipFile(overlay, "w", compression=ZIP_DEFLATED) as update:
            for name in (
                "client_installer.gd",
                "native/client_store.gd",
                "native/activation.gd",
                "manifest.json",
            ):
                update.writestr(f"{MOD}/{name}", release.read(f"{MOD}/{name}"))
            bundle_path = f"{MOD}/companion/bundle.json"
            bundle = json.loads(release.read(bundle_path))
            data = program.read_bytes()
            bundle["files"]["program.bin"] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            update.writestr(bundle_path, json.dumps(bundle))
            update.writestr(f"{MOD}/companion/program.bin", data)

        def version():
            return subprocess.check_output(
                [original["command"], *original["args"], "--version"], env=profile.env, text=True, timeout=15
            ).strip()

        self.assertEqual(profile.install(overlay)["config"], original)
        self.assertEqual(version(), "upgrade-test")
        self.assertEqual(profile.install(Path(PACKAGE))["config"], original)
        self.assertEqual(version(), f"upload-labs-mcp {bundle['version']}")

    async def test_sdk_reopens_archived_python_snapshot_in_a_new_native_process(self):
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters, stdio_client

        path = self.enterContext(installed_client_directory())
        profile = Profile(path)
        assert PACKAGE is not None
        cfg = profile.install(Path(PACKAGE))["config"]
        legacy_root = (
            Path(profile.env["LOCALAPPDATA"]) / "Upload Labs MCP"
            if os.name == "nt"
            else Path(profile.env["XDG_STATE_HOME"]) / "upload-labs-mcp"
        )
        saved = {"archive_id": "a" * 32}
        snapshots = legacy_root / "snapshots"
        snapshots.mkdir(parents=True)
        for suffix in (".json", ".meta"):
            shutil.copyfile(
                ROOT / "tests/fixtures" / ("legacy" + suffix), snapshots / (saved["archive_id"] + suffix)
            )
        doc = json.loads((ROOT / "tests/fixtures/legacy.json").read_bytes())
        params = StdioServerParameters(command=cfg["command"], args=cfg["args"], env=profile.env)

        async def call(client, tool_name, **kwargs):
            result = await client.call_tool(tool_name, kwargs)
            self.assertFalse(result.is_error, result.content)
            assert result.structured_content
            return result.structured_content["data"]

        async with asyncio.timeout(30):
            async with Client(stdio_client(params)) as client:
                listed = await call(client, "list_archives", query="ПЕРЕСТРОЙ")
                self.assertEqual(listed["records"][0]["archive_id"], saved["archive_id"])
                handle = await call(client, "snapshot", action="open", archive_id=saved["archive_id"])
                self.assertEqual(handle["session_id"], doc["session_id"])
                summary = await call(client, "query_graph", snapshot_id=handle["snapshot_id"])
                self.assertEqual((summary["selected_nodes"], summary["connections"]), (2, 1))
                self.assertEqual(summary["snapshot"]["source"], "imported")
                native_copy = await call(
                    client, "snapshot", action="save", snapshot_id=handle["snapshot_id"], name="Native copy"
                )
            async with Client(stdio_client(params)) as restarted:
                opened = await call(
                    restarted, "snapshot", action="open", archive_id=native_copy["archive_id"]
                )
                self.assertNotEqual(opened["snapshot_id"], handle["snapshot_id"])
                resource = await call(
                    restarted, "query_graph", mode="resources", snapshot_id=opened["snapshot_id"]
                )
                self.assertTrue(any(row.get("resource") == "chips" for row in resource["records"]), resource)

    async def test_real_stdio_pipes_eof_doctor_and_game_offline(self):
        base = self.enterContext(installed_client_directory())
        # Spaces, Unicode and shell metacharacters must survive the literal argv configuration.
        directory = base / "Factory & user's Ю"
        directory.mkdir()
        profile = Profile(directory)
        assert PACKAGE is not None
        result = profile.install(Path(PACKAGE))
        command = [result["config"]["command"], *result["config"]["args"]]
        self.assertNotIn("python", Path(command[0]).name.lower())
        settings = profile.profile / "upload-labs-mcp.json"
        settings.write_text('{"enabled":false,"port":43210}', encoding="utf-8")
        archives = profile.profile / "upload-labs-mcp/archives-v2"

        def run(*extra):
            return subprocess.run(
                [*command, *extra],
                cwd=base,
                env=profile.env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )

        version = run("--version")
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertIn(result["version"], version.stdout)
        alternate = base / "alternate.json"
        alternate.write_text('{"enabled":false,"port":43211}')
        for args in (("doctor", "--settings", str(alternate)), ("--settings", str(alternate), "doctor")):
            manual = run(*args, "--json")
            self.assertEqual(manual.returncode, 1)
            self.assertEqual(json.loads(manual.stdout)["port"], 43211)
        doctor = run("doctor", "--json")
        self.assertEqual(doctor.returncode, 1, doctor.stderr)
        report = json.loads(doctor.stdout)
        self.assertEqual(Path(report["settings_file"]), settings)
        self.assertEqual(Path(report["archive_dir"]), archives)
        self.assertEqual(report["code"], "disabled")
        child = await asyncio.create_subprocess_exec(
            *command,
            cwd=base,
            env=profile.env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=512 * 1024,
        )
        assert child.stdin and child.stdout and child.stderr

        async def rpc(request_id, method, params):
            assert child.stdin and child.stdout
            child.stdin.write(
                (
                    json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
                    + "\n"
                ).encode()
            )
            await child.stdin.drain()
            line = await asyncio.wait_for(child.stdout.readline(), 15)
            self.assertTrue(line, "Native helper closed stdout before replying.")
            reply = json.loads(line.decode())
            self.assertEqual(reply["id"], request_id, reply)
            self.assertNotIn("error", reply)
            return reply["result"]

        try:
            discovery = await rpc(1, "server/discover", {})
            self.assertIn("2026-07-28", discovery["supportedVersions"])
            tools = await rpc(2, "tools/list", {})
            self.assertEqual(len(tools["tools"]), 11)
            offline = await rpc(3, "tools/call", {"name": "list_archives", "arguments": {}})
            self.assertFalse(offline.get("isError"), offline)
            child.stdin.close()
            await child.stdin.wait_closed()
            self.assertEqual(await asyncio.wait_for(child.wait(), 10), 0)
            self.assertEqual(await child.stdout.read(), b"")
            self.assertNotIn(b"SCRIPT ERROR", await child.stderr.read())
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()

    def test_explicit_cleanup_retains_two_distinct_packs_and_diagnoses_archive_lock(self):
        path = self.enterContext(installed_client_directory())
        profile = Profile(path)
        assert PACKAGE is not None
        cfg = profile.install(Path(PACKAGE))["config"]
        command = [cfg["command"], *cfg["args"]]
        (profile.profile / "upload-labs-mcp.json").write_text('{"enabled":false,"port":43210}')
        folder = profile.profile / "upload-labs-mcp"
        (runtime,) = (folder / "clients").iterdir()
        programs = runtime / "programs"
        (current,) = runtime.glob("g-*")
        digest = current.read_text()
        active = programs / (digest + ".pck")
        lock = folder / "archives-v2/.native-write-lock"
        lock.mkdir(parents=True)

        def run(*extra):
            return subprocess.run(
                [*command, *extra], env=profile.env, capture_output=True, encoding="utf-8", timeout=15
            )

        def cleanup(ok):
            result = run("doctor", "--json", "--prune-client")
            self.assertEqual(result.returncode, 0 if ok else 1, (result.stdout, result.stderr))
            stats = json.loads(result.stdout)["prune_client"]
            self.assertEqual(bool(stats["error"]), not ok)
            return stats

        def marker(n, key):
            file = runtime / f"g-{n:016d}-{n:032x}"
            file.write_bytes(key.encode())
            return file

        def generation(n):
            data = active.read_bytes() + bytes([n])
            name = hashlib.sha256(data).hexdigest()
            file = programs / (name + ".pck")
            file.write_bytes(data)
            return marker(n, name), file

        old, old_pack = generation(2)
        previous, previous_pack = generation(3)
        duplicate = marker(4, previous.read_text())
        latest = marker(5, digest)
        unmanaged = programs / "user.pck"
        unmanaged.write_bytes(b"untouched")
        plain = run("doctor")
        self.assertIn(".native-write-lock", plain.stdout)
        self.assertIn("only if empty", plain.stdout)
        report = json.loads(run("doctor", "--json").stdout)
        self.assertTrue(
            any(str(lock).replace("\\", "/") in issue.replace("\\", "/") for issue in report["issues"])
        )
        self.assertTrue(lock.is_dir())
        self.assertEqual(run("--prune-client").returncode, 2)
        self.assertEqual(len(list(runtime.glob("g-*"))), 5)
        busy = runtime / ".native-client-lock"
        busy.mkdir()
        self.assertIn("maintenance", cleanup(False)["error"])
        self.assertIn("maintenance", profile.install(Path(PACKAGE), success=False)["error"])
        busy.rmdir()
        expected = old.read_bytes()
        old.write_bytes(b"invalid")
        self.assertIn("damaged", cleanup(False)["error"])
        old.write_bytes(expected)
        if os.name == "posix":
            target = path / "redirected.pck"
            old_pack.rename(target)
            old_pack.symlink_to(target)
            self.assertTrue(cleanup(False)["error"])
            old_pack.unlink()
            target.rename(old_pack)
        self.assertEqual(len(list(runtime.glob("g-*"))), 5)
        removed_bytes = old_pack.stat().st_size + 3 * 64
        stats = cleanup(True)
        self.assertEqual(
            (
                stats["retained"],
                stats["markers_removed"],
                stats["packs_removed"],
                stats["bytes_removed"],
                stats["skipped"],
            ),
            (2, 3, 1, removed_bytes, 1),
        )
        self.assertEqual(set(runtime.glob("g-*")), {latest, duplicate})
        self.assertEqual(set(programs.iterdir()), {active, previous_pack, unmanaged})
        self.assertFalse(previous.exists())
        self.assertEqual(cleanup(True)["bytes_removed"], 0)
        self.assertEqual(run("--version").returncode, 0)
        self.assertTrue(lock.is_dir())
        lock.rmdir()
        lock.write_text("preserve")
        report = json.loads(run("doctor", "--json").stdout)
        self.assertTrue(any("Unexpected archive lock" in issue for issue in report["issues"]))
        self.assertEqual(lock.read_text(), "preserve")
