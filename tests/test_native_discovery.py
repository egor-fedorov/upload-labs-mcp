"""Exercise the native helper's install inventory and settings precedence on offline fixtures."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from support import GODOT

FILENAME = "upload-labs-mcp.json"
SETTINGS = Path("pfx/drive_c/users/steamuser/AppData/Roaming/Upload Labs") / FILENAME

ROOT = Path(__file__).resolve().parents[1]


def game(root, binary=None):
    apps = root / "steamapps"
    path = apps / "common/Upload Labs"
    path.mkdir(parents=True)
    (apps / "appmanifest_3606890.acf").write_text(
        '"AppState" { "appid" "3606890" "installdir" "Upload Labs" "buildid" "26834449" }'
    )
    if binary:
        (path / binary).touch()
    return apps, path


def settings(path, port, enabled=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabled": enabled, "port": port}), encoding="utf-8")


class NativeDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = self.home / "project"
        self.project.mkdir()
        (self.project / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Discovery"\n'
        )
        if archive := os.environ.get("UPLOAD_LABS_TEST_MOD_ZIP"):
            with ZipFile(archive) as source:
                source.extractall(self.project)
        else:
            shutil.copytree(ROOT / "mods-unpacked", self.project / "mods-unpacked")
        shutil.copy(ROOT / "tests/native_discovery.gd", self.project)

    def reports(self, *examples):
        path = self.home / "cases.json"
        path.write_text(json.dumps(examples), encoding="utf-8")
        run = subprocess.run(
            [
                GODOT,
                "--headless",
                "--no-header",
                "--path",
                str(self.project),
                "--script",
                "res://native_discovery.gd",
                "--",
                str(path),
            ],
            capture_output=True,
            encoding="utf-8",
            timeout=10,
            env={**os.environ, "XDG_DATA_HOME": str(self.home / "state"), "APPDATA": str(self.home)},
        )
        self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        self.assertNotIn("SCRIPT ERROR", run.stderr)
        return [json.loads(line) for line in run.stdout.splitlines() if line]

    def test_multiple_libraries_proton_prefix_preference_precedence_and_archives(self):
        user = self.home / "player"
        main = user / ".local/share/Steam"
        apps, _ = game(main)
        extra = self.home / ('Steam "other"' if os.name == "posix" else "Other Steam Library")
        extra_apps, directory = game(extra, "Upload Labs.exe")
        (apps / "libraryfolders.vdf").write_text(
            '"libraryfolders" { // extra location\n "7" { "path" ' + json.dumps(str(extra)) + " } }"
        )
        installed = extra_apps / "compatdata/3606890" / SETTINGS
        settings(installed, 49100, False)
        prefix = self.home / "custom prefix"
        settings(prefix / SETTINGS, 49200)
        explicit = self.home / "override settings.json"
        settings(explicit, 49300)
        for folder, mod in [
            (directory / "mods", "EgorFedorov-UploadLabsMCP"),
            (extra_apps / "workshop/content/3606890/123", "Egorf-UploadLabsMCP"),
        ]:
            folder.mkdir(parents=True)
            with ZipFile(folder / "package.zip", "w", ZIP_DEFLATED) as archive:
                archive.writestr(
                    f"mods-unpacked/{mod}/manifest.json",
                    json.dumps(
                        {"namespace": mod.split("-")[0], "name": "UploadLabsMCP", "version_number": "0.1.0"}
                    ),
                )
        with ZipFile(directory / "mods/large.zip", "w", ZIP_DEFLATED) as archive:
            archive.writestr("mods-unpacked/EgorFedorov-UploadLabsMCP/manifest.json", "x" * 65537)
        env = {"HOME": str(user), "XDG_DATA_HOME": "", "UPLOAD_LABS_MCP_PORT": "49400"}
        cases = [
            {"env": env},
            {"env": {**env, "STEAM_COMPAT_DATA_PATH": str(prefix)}},
            {
                "env": {
                    **env,
                    "STEAM_COMPAT_DATA_PATH": str(prefix),
                    "UPLOAD_LABS_MCP_SETTINGS": str(explicit),
                }
            },
            {"env": {**env, "UPLOAD_LABS_MCP_SETTINGS": str(installed)}, "explicit": str(explicit)},
            {"env": env, "explicit": str(self.home / "missing")},
        ]
        standard, selected, manual, cli, missing = self.reports(*cases)
        self.assertEqual(
            (standard["settings_source"], standard["port"], standard["enabled"]), ("proton", 49100, False)
        )
        self.assertEqual(len(standard["installations"]), 2)
        usable = next(i for i in standard["installations"] if i["executable_found"])
        self.assertEqual(usable["build"], "26834449")
        self.assertEqual({m["source"] for m in usable["mods"]}, {"workshop", "manual"})
        self.assertTrue(all(m["version"] == "0.1.0" for m in usable["mods"]))
        for text in ["Multiple copies", "namespace", "oversized"]:
            self.assertTrue(any(text in issue for issue in standard["issues"]), standard)
        self.assertEqual((selected["settings_source"], selected["port"]), ("proton_prefix", 49200))
        self.assertEqual((manual["settings_source"], manual["port"], cli["port"]), ("explicit", 49300, 49300))
        self.assertEqual(missing["error"]["code"], "invalid_config")
        (apps / "common/Upload Labs/Upload Labs.exe").touch()
        ambiguous, restricted = self.reports(
            {"env": env}, {"env": {**env, "UPLOAD_LABS_MCP_STEAM_ROOT": str(extra)}}
        )
        self.assertEqual(ambiguous["error"]["code"], "ambiguous_installation")
        self.assertEqual(restricted["port"], 49100)

    @unittest.skipUnless(os.name == "posix", "POSIX Steam directories and named pipe")
    def test_flatpak_snap_alias_and_malformed_settings(self):
        for sandbox in [".var/app/com.valvesoftware.Steam/data", "snap/steam/common/.local/share"]:
            with self.subTest(sandbox=sandbox), tempfile.TemporaryDirectory() as work:
                home = Path(work) / "physical/player"
                root = home / sandbox
                game(root / "Steam", "Upload Labs.x86_64")
                config = root / "Upload Labs" / FILENAME
                settings(config, 53001)
                alias = Path(work) / "alias"
                alias.symlink_to(home, target_is_directory=True)
                host = alias / ".local/share"
                settings(host / "Upload Labs" / FILENAME, 53002)
                (host / "Steam").symlink_to(root / "Steam", target_is_directory=True)
                pipe = home / "fifo"
                if os.name == "posix":
                    os.mkfifo(pipe)
                invalid = home / "invalid.json"
                invalid.write_text('{"enabled":true,"port":34.1}')
                normal, override, fifo, malformed = self.reports(
                    {"env": {"HOME": str(alias)}},
                    {"env": {"HOME": str(alias), "UPLOAD_LABS_MCP_STEAM_ROOT": str(host / "Steam")}},
                    {"env": {"HOME": str(alias)}, "explicit": str(pipe)},
                    {"env": {"HOME": str(alias)}, "explicit": str(invalid)},
                )
                for report in [normal, override]:
                    self.assertEqual(report["port"], 53001)
                    self.assertEqual(report["settings_source"], "native")
                    self.assertEqual(Path(report["settings_file"]).resolve(), config.resolve())
                    self.assertEqual(len(report["installations"]), 1)
                for report in [fifo, malformed]:
                    self.assertEqual(report["error"]["code"], "invalid_config")

    def test_settings_share_game_port_rules(self):
        cases = []
        for i, token in enumerate(["1", "65535", "50.0", "50e0", "0", "65536", "50.5", "true", '"50"']):
            path = self.home / f"case-{i}.json"
            path.write_text('{"enabled":true,"port":' + token + "}")
            cases.append({"env": {"UPLOAD_LABS_MCP_PORT": "43210"}, "explicit": str(path)})
        results = self.reports(*cases)
        self.assertEqual([it["port"] for it in results[:4]], [1, 65535, 50, 50])
        for result in results[4:]:
            self.assertEqual(result["error"]["code"], "invalid_config")

    def test_windows_roaming_registry_and_default_or_invalid_ports(self):
        registry = self.home / "registered"
        apps, _ = game(self.home / "Windows library", "Upload Labs.exe")
        (registry / "steamapps").mkdir(parents=True)
        (registry / "steamapps/libraryfolders.vdf").write_text(
            '"libraryfolders" { "9" ' + json.dumps(str(apps.parent)) + " }"
        )
        profile = self.home / "player"
        roaming = profile / "AppData/Roaming"
        prefs = roaming / "Upload Labs" / FILENAME
        settings(prefs, 51400, False)
        windows = {"USERPROFILE": str(profile), "APPDATA": str(roaming)}
        linux = {"HOME": str(self.home / "empty")}
        normal, fallback, default, env, invalid = self.reports(
            {"env": windows, "platform": "Windows", "registered": str(registry)},
            {"env": {**windows, "UPLOAD_LABS_MCP_STEAM_ROOT": str(profile)}, "platform": "Windows"},
            {"env": linux},
            {"env": {**linux, "UPLOAD_LABS_MCP_PORT": "00051500"}},
            {"env": {**linux, "UPLOAD_LABS_MCP_PORT": "７"}},
        )
        self.assertEqual(normal["installations"][0]["runtime"], "windows")
        self.assertFalse(normal["enabled"])
        self.assertEqual(normal["port"], 51400)
        self.assertEqual(Path(fallback["settings_file"]), prefs)
        self.assertEqual(fallback["installations"], [])
        self.assertEqual((default["port_source"], default["port"]), ("default", 37689))
        self.assertEqual((env["port_source"], env["port"]), ("environment", 51500))
        self.assertEqual(invalid["error"]["code"], "invalid_config")

    def test_stripped_profiles_ignore_cwd_decoys_but_allow_absolute_overrides(self):
        for root in (".local/share", "relative", "AppData/Roaming"):
            settings(self.project / root / "Upload Labs" / FILENAME, 61999)
        game(self.project / ".local/share/Steam", "Upload Labs.x86_64")
        settings(self.project / "relative" / SETTINGS, 61998)
        explicit = self.home / "explicit.json"
        settings(explicit, 41999)
        for platform in ("Linux", "Windows"):
            env = dict.fromkeys(
                (
                    "HOME",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "XDG_DATA_HOME",
                    "XDG_STATE_HOME",
                    "STEAM_COMPAT_DATA_PATH",
                    "STEAM_COMPAT_CLIENT_INSTALL_PATH",
                ),
                "relative",
            )
            cases = [
                {"platform": platform, "registered": "relative", "env": values}
                for values in ({}, dict.fromkeys(env, ""), env)
            ]
            *reports, manual, tilde = self.reports(
                *cases, {**cases[2], "explicit": str(explicit)}, {**cases[0], "explicit": "~/prefs.json"}
            )
            for report in reports:
                self.assertEqual(report["port"], 37689, report)
                self.assertEqual(report["installations"], [])
                self.assertIsNone(report["settings_file"])
                self.assertEqual(report["legacy"], [])
                self.assertEqual(report["archive"], "")
            self.assertEqual(manual["port"], 41999)
            self.assertEqual(Path(manual["archive"]), self.home / "upload-labs-mcp/archives-v2")
            self.assertEqual(tilde["error"]["code"], "invalid_config")

    def test_absolute_data_roots_work_without_home(self):
        root = self.home / "roaming"
        settings(root / "Upload Labs" / FILENAME, 41888)
        win, linux = self.reports(
            {
                "platform": "Windows",
                "env": {
                    "APPDATA": str(root),
                    "LOCALAPPDATA": str(root),
                    "UPLOAD_LABS_MCP_STEAM_ROOT": str(self.home),
                },
            },
            {"env": {"XDG_DATA_HOME": str(root), "XDG_STATE_HOME": str(root)}},
        )
        self.assertEqual(win["port"], 41888)
        self.assertEqual(Path(win["legacy"][0]), root / "Upload Labs MCP/snapshots")
        self.assertEqual(Path(linux["legacy"][0]), root / "upload-labs-mcp/snapshots")
        self.assertEqual(Path(linux["archive"]), root / "Upload Labs/upload-labs-mcp/archives-v2")
