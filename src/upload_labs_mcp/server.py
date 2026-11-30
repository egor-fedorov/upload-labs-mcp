"""Serve live Upload Labs data over MCP stdio."""

import asyncio
import json
import os
from contextlib import suppress
from typing import Any

from mcp import types
from mcp.server import MCPServer

PROTOCOL = "upload-labs/1"
DEFAULT_PORT = 37689
TIMEOUT = 8
MAX_REPLY = 16 * 1024 * 1024
READ_ONLY = types.ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, openWorldHint=False
)

mcp = MCPServer("Upload Labs", version="0.1.0")


class BridgeError(Exception):
    """An actionable error which MCP reports to the calling client."""


class GameOffline(BridgeError):
    """No mod is listening at the configured address."""


def game_port() -> int:
    value = os.environ.get("UPLOAD_LABS_MCP_PORT", str(DEFAULT_PORT))
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 65535:
        raise BridgeError("UPLOAD_LABS_MCP_PORT must be an integer from 1 to 65535.")
    return int(value)


async def request(method: str, **params: str) -> dict[str, Any]:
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
        raise GameOffline(f"No Upload Labs mod listening on 127.0.0.1:{port}.") from exc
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
        raise BridgeError(f"{error.get('code')}: {error.get('message')}")
    if not isinstance(reply.get("result"), dict):
        raise BridgeError("Missing result in the game bridge response.")
    return reply["result"]


@mcp.tool(annotations=READ_ONLY)
async def get_status() -> dict[str, Any]:
    """Check whether the local game is offline, loading its desktop, or ready to inspect."""
    try:
        return await request("get_status")
    except GameOffline:
        return {"status": "offline", "game_version": None}


@mcp.tool(annotations=READ_ONLY)
async def get_graph() -> dict[str, Any]:
    """Read every desktop node and directed connection (output port to input port).

    Node IDs identify live instances. Follow up with get_node for resource measurements.
    """
    return await request("get_graph")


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
