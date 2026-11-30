"""Serve live Upload Labs data over MCP stdio."""

import asyncio
import json
from contextlib import suppress
from importlib.metadata import version
from typing import Annotated, Any

from mcp import types
from mcp.server import MCPServer

from .settings import BridgeError, GameOffline, game_port

PROTOCOL = "upload-labs/1"
TIMEOUT = 8
MAX_REPLY = 16 * 1024 * 1024
READ_ONLY = types.ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, openWorldHint=False
)

SERVER_VERSION = version("upload-labs-mcp")
mcp = MCPServer("Upload Labs", version=SERVER_VERSION)


async def request(method: str, **params: object) -> dict[str, Any]:
    port = game_port()
    payload = {"protocol": PROTOCOL, "method": method, **params}
    try:
        async with asyncio.timeout(TIMEOUT):
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", port, limit=MAX_REPLY
            )
            try:
                writer.write(json.dumps(payload).encode() + b"\n")
                await writer.drain()
                line = await reader.readuntil(b"\n")
            finally:
                writer.close()
                with suppress(ConnectionError):
                    await writer.wait_closed()
    except ConnectionRefusedError as exc:
        raise GameOffline(
            "not_listening", f"No Upload Labs mod listening on 127.0.0.1:{port}."
        ) from exc
    except TimeoutError as exc:
        raise BridgeError("Upload Labs did not respond before the timeout.") from exc
    except asyncio.LimitOverrunError as exc:
        raise BridgeError("The game response exceeds the 16 MiB limit.") from exc
    except (OSError, asyncio.IncompleteReadError) as exc:
        raise BridgeError("The connection to Upload Labs was interrupted.") from exc

    try:
        reply = json.loads(line)
    except (ValueError, UnicodeError) as exc:
        raise BridgeError("The game bridge sent invalid JSON.") from exc
    if not isinstance(reply, dict) or reply.get("protocol") != PROTOCOL:
        raise BridgeError("Unexpected bridge protocol. Check the mod version and port.")
    error = reply.get("error")
    if isinstance(error, dict):
        if error.get("code") == "unknown_method" and method == "get_graph_page":
            raise BridgeError(
                "upgrade_required: Install Upload Labs MCP mod 0.5.0 or later "
                "and restart the game to read graph pages."
            )
        if error.get("code") == "unknown_method" and method == "get_detailed_graph":
            raise BridgeError(
                "upgrade_required: Install Upload Labs MCP mod 0.4.0 or later and restart "
                "the game for graph port details. Use get_node for individual nodes."
            )
        if error.get("code") == "unknown_method" and method in {
            "list_groups",
            "get_filtered_graph",
        }:
            raise BridgeError(
                "upgrade_required: Install Upload Labs MCP mod 0.3.0 or later "
                "and restart the game to use graph filters."
            )
        raise BridgeError(f"{error.get('code')}: {error.get('message')}")
    if not isinstance(reply.get("result"), dict):
        raise BridgeError("Missing result in the game bridge response.")
    return reply["result"]


@mcp.tool(annotations=READ_ONLY)
async def get_status() -> dict[str, Any]:
    """Report availability, offline reason, component versions and graph capabilities."""
    try:
        result = await request("get_status")
    except GameOffline as exc:
        result = {"status": "offline", "game_version": None, "reason": exc.reason}
    return {
        "server_version": SERVER_VERSION,
        "mod_version": None,
        "supports_graph_pages": None if result["status"] == "offline" else False,
        "supports_graph_ports": None if result["status"] == "offline" else False,
        "supports_graph_filters": None if result["status"] == "offline" else False,
        **result,
    }


@mcp.tool(annotations=READ_ONLY)
async def list_groups() -> dict[str, Any]:
    """Discover category IDs with live node counts and player Node Group IDs and names."""
    return await request("list_groups")


@mcp.tool(annotations=READ_ONLY)
async def get_graph(
    categories: list[str] | None = None,
    group_ids: list[str] | None = None,
    include_neighbors: bool = False,
    include_ports: bool = False,
) -> dict[str, Any]:
    """Read nodes and directed port connections for a category or player group.

    For a subsystem, pass categories such as ["hacking"]. Discover IDs with list_groups.
    Each list selects a union. Passing both selects the intersection. To see incoming
    and outgoing cross-group connections, enable include_neighbors. external_node_ids
    identifies those extra nodes. This option requires a selector. Call get_graph()
    for the whole desktop. For a large selection, use get_graph_page.

    Set include_ports=True with a selector to read pause state, port resources,
    source/targets and count/production/required for all selected nodes in one
    snapshot. External neighbors stay summaries. A null measurement is unavailable.
    """
    selectors = {
        key: value
        for key, value in (("categories", categories), ("group_ids", group_ids))
        if value is not None
    }
    if selectors or include_neighbors or include_ports:
        method = "get_detailed_graph" if include_ports else "get_filtered_graph"
        return await request(method, **selectors, include_neighbors=include_neighbors)
    return await request("get_graph")


@mcp.tool(annotations=READ_ONLY)
async def get_graph_page(
    categories: list[str] | None = None,
    group_ids: list[str] | None = None,
    include_ports: bool | None = None,
    include_neighbors: bool | None = None,
    cursor: str | None = None,
) -> Annotated[types.CallToolResult, dict[str, Any]]:
    """Read a large graph in bounded pages of node, port and link records.

    Start with any get_graph filters, or no filters for all nodes. Membership is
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
    page = await request(
        "get_graph_page", **{key: val for key, val in options.items() if val is not None}
    )
    compact = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=compact)],
        structured_content=page,
    )


@mcp.tool(annotations=READ_ONLY)
async def get_node(node_id: str) -> dict[str, Any]:
    """Inspect one node by ID from get_graph, including its ports, neighbors and metrics.

    A port's source feeds it and its targets receive from it. Count, production and
    required are raw in-game measurements. A null measurement is unavailable.
    """
    return await request("get_node", node_id=node_id)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
