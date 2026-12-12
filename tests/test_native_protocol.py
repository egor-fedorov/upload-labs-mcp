"""Run the released stdio protocol and skill contract against the Godot host."""

import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import test_protocol as protocol
import test_skills as skills
from test_integration import ROOT
from test_native_mcp import NATIVE


def native_wire(revision, settings):
    directory = Path(settings).parent / "native-host"
    mod = Path("mods-unpacked/EgorFedorov-UploadLabsMCP/native")
    if not directory.exists():
        (directory / mod).parent.mkdir(parents=True)
        shutil.copytree(ROOT / mod, directory / mod)
        (directory / "project.godot").write_text('config_version=5\n[application]\nconfig/name="UL test"\n')
    return protocol.running_wire(
        revision,
        settings,
        command=[
            "godot",
            "--headless",
            "--no-header",
            "--path",
            str(directory),
            "--script",
            NATIVE,
            "--",
            "--settings",
            str(settings),
        ],
        env={"XDG_DATA_HOME": str(directory), "APPDATA": str(directory), "XDG_STATE_HOME": str(directory)},
    )


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4.7.2")
class NativeProtocol(protocol.WireTests):
    wire = staticmethod(native_wire)

    async def test_integral_defaults_and_numbers_round_trip(self):
        async with native_wire(protocol.MODERN, self.settings) as wire:
            listing, _ = await wire.request("tools/list", {})
            for tool in listing["tools"]:
                if tool["name"] not in {"query_graph", "observe", "snapshot"}:
                    continue
                args = {
                    k: v["default"] for k, v in tool["inputSchema"]["properties"].items() if "default" in v
                }
                for key in ("max_nodes", "max_edges", "max_depth", "max_samples", "memory_mib"):
                    if key in args:
                        self.assertIs(type(args[key]), int)
                        args[key] = float(args[key])
                if tool["name"] == "observe":
                    args["action"] = "start"
                args["scope"] = {"radius": 0.0}
                result, _ = await wire.tool(tool["name"], args)
                self.assertFalse(result["isError"], result)
            captures = len(self.methods)
            for value in (True, "50", 50.1, 1e20):
                result, _ = await wire.tool("query_graph", {"max_nodes": value})
                self.assertEqual(result["structuredContent"]["error"]["code"], "bad_request")
            self.assertEqual(len(self.methods), captures)


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4.7.2")
class NativeSkills(skills.SkillWireTests):
    wire = staticmethod(native_wire)


@unittest.skipUnless(shutil.which("godot"), "requires Godot 4.7.2")
class NativeWireBounds(unittest.IsolatedAsyncioTestCase):
    async def test_only_local_diagnostics_include_settings_paths(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        marker = "private-profile-do-not-disclose"
        settings = directory / (marker + ".json")
        for contents in (None, "{}"):
            if contents:
                settings.write_text(contents)
            async with native_wire(protocol.MODERN, settings) as wire:
                for tool in ("get_status", "snapshot"):
                    result, _ = await wire.tool(tool)
                    self.assertNotIn(marker, json.dumps(result))
                    self.assertEqual(result["structuredContent"]["error"]["code"], "invalid_config")
                await wire.send("resources/read", {"uri": "upload-labs://catalog/files"})
                async with asyncio.timeout(5):
                    raw = await wire.process.stdout.readline()
                self.assertNotIn(marker.encode(), raw)
                self.assertEqual(json.loads(raw)["error"]["data"]["code"], "invalid_config")

    async def test_invalid_frames_resynchronize_without_rounding_request_ids(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = directory / "settings.json"
        settings.write_text('{"enabled":false,"port":37689}')
        async with native_wire(protocol.MODERN, settings) as wire:
            stdin, stdout = wire.process.stdin, wire.process.stdout
            for body in [
                b'{"a":1,"a":2}',
                b'{"a":1,}',
                b"[1,]",
                b'"\\udfff"',
                b"1e999",
                b"9223372036854775808",
                b"\xff",
                b"x" * 65537,
            ]:
                stdin.write(body + b"\n")
                await stdin.drain()
                error = json.loads(await stdout.readline())
                self.assertEqual(error["error"]["code"], -32700)
            key = 2**53 + 1
            stdin.write(json.dumps({"jsonrpc": "2.0", "id": key, "method": "ping"}).encode() + b"\n")
            await stdin.drain()
            reply = json.loads(await stdout.readline())
            self.assertEqual(reply["id"], key)
