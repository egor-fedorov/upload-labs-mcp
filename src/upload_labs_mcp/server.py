"""Serve live Upload Labs data over MCP stdio."""

import argparse
import os
from collections.abc import Awaitable
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

from mcp import types

from . import contracts
from .history import compact
from .service import READ, Analytics, UploadLabsServer, register
from .settings import BridgeError, GameOffline
from .skill_catalog import SkillCatalog
from .transport import request

SERVER_VERSION = version("upload-labs-mcp")

analytics = Analytics(request)


@asynccontextmanager
async def lifespan(app):
    try:
        yield {}
    finally:
        await analytics.close()


skills = SkillCatalog()
mcp = UploadLabsServer(
    "Upload Labs", history=analytics.history, version=SERVER_VERSION, lifespan=lifespan, extensions=[skills]
)
skills.register_prompts(mcp)


async def legacy_result(operation: Awaitable[dict]) -> types.CallToolResult:
    try:
        value = await operation
        failed = False
    except BridgeError as exc:
        value = {
            "error": {
                "code": getattr(exc, "code", "config_invalid"),
                "stage": getattr(exc, "stage", "bridge"),
                "retryable": getattr(exc, "code", "") in {"scene_loading", "timeout"},
                "hint": str(exc),
            }
        }
        failed = True
    return types.CallToolResult(
        is_error=failed,
        content=[types.TextContent(type="text", text=compact(value))],
        structured_content=value,
    )


@mcp.tool(annotations=READ)
async def get_status() -> Annotated[types.CallToolResult, contracts.LegacyResult[contracts.Status]]:
    """Report availability, offline reason, component versions and graph capabilities."""
    return await legacy_result(_status())


async def _status() -> dict:
    try:
        result = await request("get_status")
    except GameOffline as exc:
        result = {"status": "offline", "game_version": None, "reason": exc.reason}
    return {
        "server_version": SERVER_VERSION,
        "mod_version": None,
        "supports_snapshots": None if result["status"] == "offline" else False,
        "supports_graph_pages": None if result["status"] == "offline" else False,
        "supports_graph_ports": None if result["status"] == "offline" else False,
        "supports_graph_filters": None if result["status"] == "offline" else False,
        **result,
    }


@mcp.tool(annotations=READ)
async def list_groups() -> Annotated[types.CallToolResult, contracts.LegacyResult[contracts.Groups]]:
    """Discover category IDs with live node counts and player Node Group IDs and names."""
    return await legacy_result(request("list_groups"))


@mcp.tool(annotations=READ)
async def get_graph(
    categories: list[str] | None = None,
    group_ids: list[str] | None = None,
    include_neighbors: bool = False,
    include_ports: bool = False,
) -> Annotated[types.CallToolResult, contracts.LegacyResult[contracts.Graph]]:
    """Read live nodes and directed connections in one frame. Use snapshot for post-tick analysis.

    For a subsystem, pass categories such as ["hacking"]. Discover IDs with list_groups.
    Each list selects a union. Passing both selects the intersection. To see incoming
    and outgoing cross-group connections, enable include_neighbors. external_node_ids
    identifies those extra nodes. This option requires a selector. Call get_graph()
    for the whole desktop. For a large selection, use get_graph_page.

    Set include_ports=True with a selector to read pause state, port resources,
    source/targets and count/production/required for all selected nodes in one
    call. External neighbors stay summaries. A null measurement is unavailable.
    """
    selectors = {
        key: value
        for key, value in (("categories", categories), ("group_ids", group_ids))
        if value is not None
    }
    if selectors or include_neighbors or include_ports:
        method = "get_detailed_graph" if include_ports else "get_filtered_graph"
        return await legacy_result(request(method, **selectors, include_neighbors=include_neighbors))
    return await legacy_result(request("get_graph"))


@mcp.tool(annotations=READ)
async def get_graph_page(
    categories: list[str] | None = None,
    group_ids: list[str] | None = None,
    include_ports: bool | None = None,
    include_neighbors: bool | None = None,
    cursor: str | None = None,
) -> Annotated[types.CallToolResult, contracts.LegacyResult[contracts.Page]]:
    """Read a large graph in bounded pages of node, port and link records.

    Start with categories=["hacking"], group_ids, or no filters for all nodes. Membership is
    fixed at the start. Each node and its links are sampled when visited. A
    connection points from an output to an input. A port_target records an
    outgoing link outside a selection when external neighbors are omitted.
    Continue with the returned next_cursor alone. Stop when it is null.
    Cursors expire after two idle minutes or a desktop change.
    """
    options = {
        "categories": categories,
        "group_ids": group_ids,
        "include_ports": include_ports,
        "include_neighbors": include_neighbors,
        "cursor": cursor,
    }
    return await legacy_result(
        request("get_graph_page", **{key: val for key, val in options.items() if val is not None})
    )


@mcp.tool(annotations=READ)
async def get_node(node_id: str) -> Annotated[types.CallToolResult, contracts.LegacyResult[contracts.Node]]:
    """Inspect one node by ID from get_graph, including its ports, neighbors and metrics.

    A port's source feeds it and its targets receive from it. Count, production and
    required are raw in-game measurements. A null measurement is unavailable.
    """
    return await legacy_result(request("get_node", node_id=node_id))


register(mcp, analytics)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="upload-labs-mcp", description="Start the Upload Labs MCP stdio server."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {SERVER_VERSION}")
    parser.add_argument("--settings", type=Path, help="Use this game settings JSON file.")
    commands = parser.add_subparsers(dest="command")
    probe = commands.add_parser("doctor", help="Check game settings and the running bridge.")
    probe.add_argument(
        "--settings", type=Path, default=argparse.SUPPRESS, help="Use this game settings JSON file."
    )
    probe.add_argument("--json", action="store_true", help="Print a machine-readable report.")
    args = parser.parse_args()
    if args.command == "doctor":
        from .doctor import run

        raise SystemExit(run(args.settings, args.json))
    if args.settings is not None:
        os.environ["UPLOAD_LABS_MCP_SETTINGS"] = str(args.settings)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
