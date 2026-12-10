"""Read the skill catalog through stdio with the game bridge disabled."""

import hashlib
import json
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path

import yaml
from test_protocol import MODERN, running_wire

PROMPTS = {
    "upload-labs-investigate-idle": ("investigate_idle", {"node_id": "node-1"}),
    "upload-labs-compare-rebuild": ("compare_rebuild", {"category": "research"}),
    "upload-labs-trace-resources": ("inspect_resources", {"category": "hacking"}),
}


class SkillWireTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def wire(revision, settings):
        return running_wire(revision, settings)

    def setUp(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = data / "settings.json"
        self.settings.write_text(json.dumps({"enabled": False, "port": 37689}))

    async def test_extension_discovery_and_integrity_offline(self):
        async with self.wire(MODERN, self.settings) as wire:
            discovery, _ = await wire.request("server/discover", {})
            caps = discovery["capabilities"]
            self.assertIn("resources", caps)
            self.assertEqual(caps["extensions"]["io.modelcontextprotocol/skills"], {})
            listing, _ = await wire.request("skills/list", {})
            self.assertEqual(listing["resultType"], "complete")
            self.assertEqual(listing["ttlMs"], 0)
            self.assertEqual(listing["cacheScope"], "public")
            self.assertCountEqual([s["frontmatter"]["name"] for s in listing["skills"]], PROMPTS)
            for listed in listing["skills"]:
                name = listed["frontmatter"]["name"]
                uri = f"skill://{name}/SKILL.md"
                self.assertEqual(listed["uri"], uri)
                detail, _ = await wire.request("skills/get", {"uri": uri})
                self.assertEqual(detail["skill"], listed)
                read, _ = await wire.request("resources/read", {"uri": uri})
                text = read["contents"][0]["text"]
                packaged = files("upload_labs_mcp").joinpath("skills", name, "SKILL.md").read_bytes()
                self.assertEqual(text.encode(), packaged)
                self.assertEqual(listed["frontmatter"], yaml.safe_load(text.split("---", 2)[1]))
                self.assertEqual(
                    listed["resources"],
                    [
                        {
                            "uri": uri,
                            "size": len(packaged),
                            "digest": "sha256:" + hashlib.sha256(packaged).hexdigest(),
                        }
                    ],
                )
            for method, params in [
                ("skills/get", {"uri": "skill://missing/SKILL.md"}),
                ("skills/list", {"cursor": "bogus"}),
                ("resources/read", {"uri": "skill://missing/SKILL.md"}),
            ]:
                with self.assertRaises(AssertionError) as failure:
                    await wire.request(method, params)
                self.assertEqual(failure.exception.args[0]["error"]["code"], -32602)

    async def test_legacy_prompts_use_packaged_skill_instructions(self):
        async with self.wire("2025-11-25", self.settings) as wire:
            resources, _ = await wire.request("resources/list", {})
            available = {item["uri"]: item for item in resources["resources"]}
            for name, (prompt, selection) in PROMPTS.items():
                uri = f"skill://{name}/SKILL.md"
                self.assertEqual(available[uri]["mimeType"], "text/markdown")
                read, _ = await wire.request("resources/read", {"uri": uri})
                _, frontmatter, instructions = read["contents"][0]["text"].split("---", 2)
                self.assertEqual(yaml.safe_load(frontmatter)["description"], available[uri]["description"])
                rendered, _ = await wire.request("prompts/get", {"name": prompt, "arguments": selection})
                message = rendered["messages"][0]["content"]["text"]
                self.assertIn(instructions.strip(), message)
                self.assertIn(json.dumps(selection), message)
