import json
import os
import subprocess
import sysconfig
import tempfile
import unittest
from importlib.metadata import version
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from upload_labs_mcp import doctor
from upload_labs_mcp.settings import DEFAULT_PORT, FILENAME, SETTINGS, resolve_connection


def install(root, windows=True, executable=True):
    apps = root / "steamapps"
    game = apps / "common/Upload Labs"
    game.mkdir(exist_ok=True, parents=True)
    (apps / "appmanifest_3606890.acf").write_text(
        '"AppState" { "appid" "3606890" "installdir" "Upload Labs" "buildid" "26834449" }'
    )
    if executable:
        (game / ("Upload Labs.exe" if windows else "Upload Labs.x86_64")).touch()
    return apps, game


def save(path, enabled=True, port=51515):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabled": enabled, "port": port}))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("upload_labs_mcp.settings.WINDOWS", False))
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home / "Data"
        self.root = self.data / "Steam"
        self.env = {"XDG_DATA_HOME": str(self.data)}

    def resolve(self, **kwargs):
        return resolve_connection(env=self.env, home=self.home, **kwargs)

    def test_scoped_settings_and_port_precedence(self):
        apps, _ = install(self.root)
        stored = apps / "compatdata/3606890" / SETTINGS
        self.assertEqual(self.resolve().port, DEFAULT_PORT)
        self.env["UPLOAD_LABS_MCP_PORT"] = "50001"
        self.assertEqual(self.resolve().port, 50001)
        save(stored, False)
        self.assertIs(self.resolve().enabled, False)
        self.assertEqual(self.resolve().port, 51515)
        self.env["STEAM_COMPAT_DATA_PATH"] = str(self.home / "profile")
        save(self.home / "profile" / SETTINGS, port=50002)
        self.assertEqual(self.resolve().port, 50002)
        manual = self.home / "custom.json"
        self.env["UPLOAD_LABS_MCP_SETTINGS"] = str(manual)
        self.assertEqual(self.resolve().error.code, "invalid_config")
        save(manual, port=50003)
        self.assertEqual(self.resolve().port, 50003)
        save(manual, port=50004)
        self.assertEqual(self.resolve().port, 50004)
        self.assertEqual(self.resolve(settings=stored).port, 51515)

    def test_invalid_settings_and_port(self):
        for port in ["0", "99999", "abc", "١", "", "7" * 6000]:
            self.env["UPLOAD_LABS_MCP_PORT"] = port
            self.assertEqual(self.resolve().error.code, "invalid_config")
        settings = self.home / "settings"
        for contents in ("{", "[]", '{"enabled":true,"port":true}', '{"enabled":true,"port":3.5}'):
            settings.write_text(contents)
            self.assertEqual(self.resolve(settings=settings).error.stage, "settings")
        self.assertEqual(self.resolve(settings=self.home).error.code, "invalid_config")

    def test_fifo_returns_without_blocking(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("POSIX named pipes")
        pipe = self.home / "fifo"
        os.mkfifo(pipe)
        self.assertEqual(self.resolve(settings=pipe).error.code, "invalid_config")

    def test_extra_library_stale_and_duplicate_installations(self):
        apps, game = install(self.root, executable=False)
        extra = self.home / ('Game "Library"' if os.name != "nt" else "Game Library")
        extra_apps, _ = install(extra)
        escaped = str(extra).replace("\\", "\\\\").replace('"', '\\"')
        (apps / "libraryfolders.vdf").write_text(f'"libraryfolders" {{ "1" {{ "path" "{escaped}" }} }}')
        save(extra_apps / "compatdata/3606890" / SETTINGS)
        result = self.resolve()
        self.assertEqual(result.port, 51515)
        self.assertEqual(len(result.installs), 2)
        self.assertTrue(result.issues)
        (game / "Upload Labs.exe").touch()
        self.assertEqual(self.resolve().error.code, "ambiguous_installation")
        self.env["UPLOAD_LABS_MCP_STEAM_ROOT"] = str(extra)
        self.assertEqual(self.resolve().port, 51515)

    @unittest.skipIf(os.name == "nt", "Linux Steam and Flatpak symlinks")
    def test_native_flatpak_and_symlinked_roots(self):
        flat = self.home / ".var/app/com.valvesoftware.Steam/data"
        install(flat / "Steam", windows=False)
        save(flat / "Upload Labs" / FILENAME)
        result = self.resolve()
        self.assertEqual(result.settings_source, "native")
        self.assertEqual(result.settings, flat / "Upload Labs" / FILENAME)
        self.assertEqual(result.port, 51515)
        self.root.parent.mkdir(parents=True)
        self.root.symlink_to(flat / "Steam")
        self.assertEqual(self.resolve().settings, flat / "Upload Labs" / FILENAME)
        self.root.unlink()
        _, game = install(self.root)
        (self.home / ".steam").mkdir()
        (self.home / ".steam/steam").symlink_to(self.root)
        self.assertEqual(len(self.resolve().installs), 2)
        (game / "Upload Labs.exe").unlink()
        self.assertEqual(self.resolve().settings_source, "native")

    @unittest.skipIf(os.name == "nt", "Linux Steam profile symlinks")
    def test_redirected_home_and_steam_alias_use_sandbox_preferences(self):
        for user_data in (".var/app/com.valvesoftware.Steam/data", "snap/steam/common/.local/share"):
            with self.subTest(user_data=user_data), tempfile.TemporaryDirectory() as work:
                root = Path(work).resolve()
                physical = root / "var/home"
                physical.mkdir(parents=True)
                home = root / "home"
                home.symlink_to(physical, target_is_directory=True)
                sandbox = physical / "player" / user_data
                install(sandbox / "Steam", windows=False)
                expected = sandbox / "Upload Labs" / FILENAME
                save(expected, port=51516)
                host = home / "player/.local/share"
                save(host / "Upload Labs" / FILENAME, port=51517)
                (host / "Steam").symlink_to(sandbox / "Steam", target_is_directory=True)
                for env in ({}, {"UPLOAD_LABS_MCP_STEAM_ROOT": str(host / "Steam")}):
                    result = resolve_connection(env=env, home=home / "player")
                    self.assertEqual(len(result.installs), 1)
                    self.assertEqual(result.settings, expected)
                    self.assertEqual(result.port, 51516)

    def test_empty_xdg_and_snap_library(self):
        self.env["XDG_DATA_HOME"] = ""
        host = self.home / ".local/share"
        install(host / "Steam", windows=False)
        save(host / "Upload Labs" / FILENAME)
        self.assertEqual(self.resolve().settings, host / "Upload Labs" / FILENAME)
        snap_data = self.home / "snap/steam/common/.local/share"
        snap = snap_data / "Steam"
        apps = snap / "steamapps"
        apps.mkdir(parents=True)
        other = self.home / "Library two"
        extra_apps, game = install(other, windows=False)
        (apps / "libraryfolders.vdf").write_text(
            '"libraryfolders" { "1" { "path" ' + json.dumps(str(other)) + " } }"
        )
        self.assertEqual(self.resolve().error.code, "ambiguous_installation")
        self.env["UPLOAD_LABS_MCP_STEAM_ROOT"] = str(snap)
        save(snap_data / "Upload Labs" / FILENAME, port=51516)
        self.assertEqual(self.resolve().port, 51516)
        (game / "Upload Labs.x86_64").rename(game / "Upload Labs.exe")
        save(extra_apps / "compatdata/3606890" / SETTINGS, port=51517)
        self.assertEqual(self.resolve().port, 51517)

    def test_windows_steam_libraries_and_roaming_preferences(self):
        self.enterContext(patch("upload_labs_mcp.settings.WINDOWS", True))
        registered_root = self.home / "Steam installation"
        self.enterContext(patch("upload_labs_mcp.settings._windows_steam_root", return_value=registered_root))
        library = self.home / "Game library"
        install(library)
        apps = registered_root / "steamapps"
        apps.mkdir(parents=True)
        (apps / "libraryfolders.vdf").write_text(
            '"libraryfolders" { "1" { "path" ' + json.dumps(str(library)) + " } }"
        )
        self.env.update({"APPDATA": str(self.data), "ProgramFiles(x86)": str(self.home / "Program Files")})
        prefs = self.data / "Upload Labs" / FILENAME
        save(prefs, False)
        result = self.resolve()
        self.assertTrue(result.installs[0].directory.samefile(library / "steamapps/common/Upload Labs"))
        self.assertEqual(result.installs[0].runtime, "windows")
        self.assertEqual((result.settings, result.settings_source, result.enabled), (prefs, "windows", False))
        self.assertEqual(result.port, 51515)
        self.env["UPLOAD_LABS_MCP_STEAM_ROOT"] = str(self.root)
        result = self.resolve()
        self.assertEqual(result.installs, [])
        self.assertEqual(result.settings, prefs)
        self.assertFalse(result.enabled)
        explicit = self.home / "override.json"
        save(explicit, port=51516)
        self.assertEqual(self.resolve(settings=explicit).port, 51516)

    def test_duplicate_archives_are_identified_by_manifest(self):
        apps, game = install(self.root)
        for folder, mod_id in [
            (game / "mods", "EgorFedorov-UploadLabsMCP"),
            (apps / "workshop/content/3606890/123", "Egorf-UploadLabsMCP"),
        ]:
            folder.mkdir(parents=True)
            with ZipFile(folder / "bundle.zip", "w") as archive:
                archive.writestr(
                    f"mods-unpacked/{mod_id}/manifest.json",
                    json.dumps(
                        {
                            "name": "UploadLabsMCP",
                            "namespace": mod_id.split("-")[0],
                            "version_number": "0.5.0",
                        }
                    ),
                )
        report = doctor._report(self.resolve(inventory=True))
        self.assertEqual({m["source"] for m in report["installations"][0]["mods"]}, {"workshop", "manual"})
        self.assertTrue(any("Multiple copies" in w for w in report["issues"]))
        self.assertTrue(any("namespace" in w for w in report["issues"]))


class CommandLineTests(unittest.TestCase):
    def test_version_and_settings_on_either_side_of_doctor(self):
        cli = Path(sysconfig.get_path("scripts")) / (
            "upload-labs-mcp.exe" if os.name == "nt" else "upload-labs-mcp"
        )
        with tempfile.TemporaryDirectory() as work:
            settings = Path(work) / "настройки.json"
            save(settings, False)
            args = ["--settings", str(settings)]
            env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
            for command in (["doctor", *args], [*args, "doctor"]):
                result = subprocess.run(
                    [cli, *command, "--json"], cwd=work, env=env, capture_output=True, timeout=15
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue(result.stdout, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual((report["code"], report["settings_file"]), ("disabled", str(settings)))
            human = subprocess.run([cli, "doctor", *args], cwd=work, env=env, capture_output=True, timeout=15)
            self.assertIn(b"disabled.", human.stdout, human.stderr)
            info = subprocess.check_output([cli, "--version"], cwd=work, timeout=15)
            self.assertEqual(info.decode().strip(), f"upload-labs-mcp {version('upload-labs-mcp')}")


class DoctorHandshakeTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_then_selected_port(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"UPLOAD_LABS_MCP_STEAM_ROOT": str(root)}, clear=True))
        self.enterContext(patch.object(Path, "home", side_effect=RuntimeError("Profile is unavailable")))
        settings = root / FILENAME

        probe = AsyncMock(
            return_value={
                "status": "ready",
                "mod_version": version("upload-labs-mcp"),
                "game_version": "3.0.16",
            }
        )
        with patch("upload_labs_mcp.transport.request_at", probe):
            save(settings, False)
            disabled = await doctor.diagnose(settings)
            self.assertEqual(disabled["code"], "disabled")
            probe.assert_not_awaited()
            save(settings)
            ready = await doctor.diagnose(settings)
            self.assertEqual(ready["code"], "ready")
            probe.assert_awaited_once_with(51515, "get_status")
            probe.return_value = {**ready["game"], "adapter_state": "scene_loading"}
            self.assertEqual((await doctor.diagnose(settings))["code"], "loading")
            probe.return_value = {"status": "ready", "mod_version": "0.2.0"}
            self.assertEqual((await doctor.diagnose(settings))["code"], "version_mismatch")
            probe.return_value = {"status": "ready", "adapter_state": "adapter_incompatible"}
            self.assertEqual((await doctor.diagnose(settings))["code"], "adapter_incompatible")
            probe.return_value = {
                **probe.return_value,
                "expected_game_version": "3.0.16",
                "game_version": "3.0.17",
                "supports_graph_filters": True,
            }
            action = (await doctor.diagnose(settings))["action"]
            for value in ("3.0.16", "3.0.17", "get_graph"):
                self.assertIn(value, action)
            probe.return_value = {}
            self.assertEqual((await doctor.diagnose(settings))["code"], "protocol_mismatch")
            probe.side_effect = TimeoutError()
            self.assertEqual((await doctor.diagnose(settings))["code"], "timeout")
