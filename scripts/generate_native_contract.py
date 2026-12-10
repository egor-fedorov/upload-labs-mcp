"""Generate the Godot catalog and schema from the locked reference MCP implementation."""

import argparse
import asyncio
import inspect
import json
from pathlib import Path
from typing import Any

from upload_labs_mcp.contracts import Resource, SnapshotDoc
from upload_labs_mcp.server import mcp, skills

NATIVE = Path(__file__).resolve().parents[1] / "mods-unpacked/EgorFedorov-UploadLabsMCP/native"


async def documents() -> dict:
    catalog: dict[str, Any] = {"resourceSchema": Resource.model_json_schema(by_alias=True)}
    for key, getter in (
        ("tools", mcp.list_tools),
        ("prompts", mcp.list_prompts),
        ("resources", mcp.list_resources),
        ("resourceTemplates", mcp.list_resource_templates),
    ):
        catalog[key] = [
            obj.model_dump(mode="json", by_alias=True, exclude_none=True) for obj in await getter()
        ]
    # Python 3.13+ strips leading indentation in compiled docstrings. Normalize
    # multiline tool descriptions from older interpreters to the same wire text.
    for tool in catalog["tools"]:
        description = tool.get("description", "")
        if "\n" in description:
            tool["description"] = inspect.cleandoc(description) + "\n"
    help_uri = "upload-labs://help/measurements"
    help_resource = mcp._resource_manager._resources[help_uri]
    read_help = getattr(help_resource, "fn")
    catalog["text"] = {help_uri: read_help()}
    catalog["skills"] = []
    catalog["instructions"] = {}
    for skill in skills.skills.values():
        catalog["skills"].append(skill.entry)
        catalog["text"][skill.entry["uri"]] = skill.resource.text
        catalog["instructions"][skill.entry["frontmatter"]["name"]] = skill.instructions
    return {"catalog.json": catalog, "snapshot.schema.json": SnapshotDoc.model_json_schema(by_alias=True)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, value in asyncio.run(documents()).items():
        target = NATIVE / name
        payload = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        if args.check:
            if target.read_bytes() != payload:
                raise SystemExit(f"Regenerate {target} with {Path(__file__).name}")
        else:
            target.write_bytes(payload)


if __name__ == "__main__":
    main()
