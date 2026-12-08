"""Publish the packaged Agent Skills over SEP-2640 and as ordinary MCP prompts."""

import hashlib
import json
import re
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

import yaml
from mcp import types
from mcp.server import MCPServer
from mcp.server.context import ServerRequestContext
from mcp.server.extension import Extension, MethodBinding, ResourceBinding
from mcp.server.mcpserver.resources import TextResource
from mcp.shared.exceptions import MCPError


class GetSkillParams(types.RequestParams):
    uri: str


@dataclass(frozen=True)
class Skill:
    resource: TextResource
    entry: dict[str, Any]
    instructions: str


def load_skill(name: str, raw: bytes) -> Skill:
    text = raw.decode("utf-8")
    match = re.fullmatch(r"---\r?\n(.+?)^---\r?\n(.*)", text, re.MULTILINE | re.DOTALL)
    if not match:
        raise ValueError(f"{name}/SKILL.md is missing its YAML frontmatter")
    frontmatter = yaml.safe_load(match[1])
    if not isinstance(frontmatter, dict) or frontmatter.get("name") != name:
        raise ValueError(f"The name in {name}/SKILL.md must match its directory")
    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError(f"{name}/SKILL.md is missing its description")
    uri = f"skill://{name}/SKILL.md"
    resource = TextResource(uri=uri, name=name, description=description, mime_type="text/markdown", text=text)
    manifest = {"uri": uri, "digest": "sha256:" + hashlib.sha256(raw).hexdigest(), "size": len(raw)}
    return Skill(
        resource, {"uri": uri, "frontmatter": frontmatter, "resources": [manifest]}, match[2].strip()
    )


def result(ctx: ServerRequestContext, **data: Any) -> dict:
    if ctx.protocol_version >= "2026-07-28":
        data.update(resultType="complete", ttlMs=0, cacheScope="public")
    return data


class SkillCatalog(Extension):
    identifier = "io.modelcontextprotocol/skills"

    def __init__(self):
        self.skills: dict[str, Skill] = {}
        root = files("upload_labs_mcp").joinpath("skills")
        for folder in sorted(root.iterdir(), key=lambda path: path.name):
            source = folder.joinpath("SKILL.md")
            if source.is_file():
                skill = load_skill(folder.name, source.read_bytes())
                self.skills[skill.resource.uri] = skill

    def resources(self):
        return [ResourceBinding(skill.resource) for skill in self.skills.values()]

    def methods(self):
        return [
            MethodBinding("skills/list", types.PaginatedRequestParams, self.list_skills),
            MethodBinding("skills/get", GetSkillParams, self.get_skill),
        ]

    async def list_skills(self, ctx: ServerRequestContext, params: types.PaginatedRequestParams) -> dict:
        if params.cursor is not None:
            raise MCPError(code=types.INVALID_PARAMS, message="Unknown skill catalog cursor.")
        return result(ctx, skills=[skill.entry for skill in self.skills.values()])

    async def get_skill(self, ctx: ServerRequestContext, params: GetSkillParams) -> dict:
        skill = self.skills.get(params.uri)
        if skill is None:
            raise MCPError(code=types.INVALID_PARAMS, message="Unknown packaged skill.")
        return result(ctx, skill=skill.entry)

    def prompt(self, name: str, **selection: str) -> str:
        instructions = self.skills[f"skill://{name}/SKILL.md"].instructions
        return instructions + "\n\nPlayer selection: " + json.dumps(selection, ensure_ascii=False)

    def register_prompts(self, server: MCPServer) -> None:
        @server.prompt()
        def compare_rebuild(category: str) -> str:
            """Record a baseline and verify the effect of a player rebuild."""
            return self.prompt("upload-labs-compare-rebuild", category=category)

        @server.prompt()
        def investigate_idle(node_id: str) -> str:
            """Observe a local chain and explain an idle node."""
            return self.prompt("upload-labs-investigate-idle", node_id=node_id)

        @server.prompt()
        def inspect_resources(category: str) -> str:
            """Identify resources, suppliers and consumers in a category."""
            return self.prompt("upload-labs-trace-resources", category=category)
