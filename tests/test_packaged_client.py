"""Mount the Workshop ZIP, prepare the optional client and exercise real host pipes."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
MOD = "mods-unpacked/EgorFedorov-UploadLabsMCP"
PACKAGE = os.environ.get("UPLOAD_LABS_TEST_MOD_ZIP")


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
        binary = shutil.which("godot_console") or shutil.which("godot")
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


@unittest.skipUnless(shutil.which("godot"), "requires Godot")
class InstallerTests(unittest.TestCase):
    def test_bad_member_does_not_activate_a_partial_install_and_reprepare_verifies(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profile = Profile(path)
        archive = path / "installer-fixture.zip"
        host = "windows-x86_64" if os.name == "nt" else "linux-x86_64"
        files = {
            "program.bin": b"test program",
            host + ".bin": b"stand-in binary",
            "Godot-LICENSE.txt": b"license",
            "Godot-COPYRIGHT.txt": b"copyright",
            "MCP-LICENSE.txt": b"project license",
            "launch.sh": b"test script",
        }
        meta = {k: {"size": len(v), "sha256": hashlib.sha256(v).hexdigest()} for k, v in files.items()}

        def write_bundle(version, damage=False):
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as out:
                out.write(ROOT / MOD / "client_installer.gd", f"{MOD}/client_installer.gd")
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
        self.assertEqual(list(parent.iterdir()), [])
        write_bundle("0.2.0")
        original = profile.install(archive)
        self.assertFalse(original["already_installed"])
        self.assertTrue(profile.install(archive)["already_installed"])
        (installed,) = parent.iterdir()
        write_bundle("0.2.1", damage=True)
        self.assertIn("verification", profile.install(archive, success=False)["error"])
        self.assertEqual(list(parent.iterdir()), [installed])
        write_bundle("0.2.1")
        self.assertNotEqual(profile.install(archive)["config"], original["config"])
        (installed / "analyzer.pck").write_bytes(b"modified")
        write_bundle("0.2.0")
        self.assertIn("failed verification", profile.install(archive, success=False)["error"])


@unittest.skipUnless(
    PACKAGE and shutil.which("godot"), "set UPLOAD_LABS_TEST_MOD_ZIP for the native release gate"
)
class PackagedClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_pipes_eof_doctor_and_game_offline(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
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
