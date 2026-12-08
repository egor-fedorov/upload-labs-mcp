"""One bounded loopback request per call, shared by MCP and the doctor CLI."""

import asyncio
import json
from contextlib import suppress
from typing import Any

from pydantic import ValidationError

from .contracts import (
    MAX_GODOT_INT,
    MIN_GODOT_INT,
    Graph,
    Groups,
    Model,
    Node,
    Page,
    Resource,
    SnapshotDoc,
    Status,
)
from .settings import BridgeError, GameOffline, game_port

PROTOCOL = "upload-labs/1"
TIMEOUT = 8
MAX_REPLY = 16 * 1024 * 1024
MODELS: dict[str, type[Model]] = {
    "get_status": Status,
    "list_groups": Groups,
    "get_graph_page": Page,
    "get_graph": Graph,
    "get_filtered_graph": Graph,
    "get_detailed_graph": Graph,
    "get_node": Node,
    "capture_snapshot": SnapshotDoc,
    "get_resource_info": Resource,
}
OPTIONAL_METHODS = {
    "list_groups",
    "get_filtered_graph",
    "get_detailed_graph",
    "get_graph_page",
    "capture_snapshot",
    "get_resource_info",
}


class WireError(BridgeError):
    def __init__(self, code: str, message: str, stage: str = "bridge"):
        super().__init__(f"{code}: {message}")
        self.code, self.stage = code, stage


def strict_json(data: bytes | str):
    def invalid(value):
        raise ValueError(f"Invalid JSON number {value}")

    def integer(value):
        if len(value) <= 20:
            number = int(value)
            if MIN_GODOT_INT <= number <= MAX_GODOT_INT:
                return number
        raise ValueError("JSON integer is outside the game's signed 64-bit range.")

    def finite(value):
        number = float(value)
        if abs(number) == float("inf"):
            return invalid(value)
        return number

    if isinstance(data, bytes):
        data = data.decode("utf-8")
    elif not data.isascii():
        data.encode("utf-8")
    decoded = json.loads(data, parse_constant=invalid, parse_float=finite, parse_int=integer)
    # json.loads accepts escaped lone surrogates, which cannot be emitted over UTF-8.
    # Godot emits ordinary text directly; only escaped Unicode needs this additional check.
    if "\\u" in data:
        json.dumps(decoded, ensure_ascii=False).encode("utf-8")
    return decoded


async def request_at(port: int, method: str, **params: object) -> dict[str, Any]:
    try:
        payload = (
            json.dumps(
                {"protocol": PROTOCOL, "method": method, **params},
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise WireError(
            "bad_request", "Expected finite JSON parameters with valid Unicode text.", "input"
        ) from exc
    if len(payload) > 4096:
        raise WireError("bad_request", "Select fewer IDs to fit the 4096-byte bridge request.", "input")
    try:
        async with asyncio.timeout(TIMEOUT):
            reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=MAX_REPLY)
            try:
                writer.write(payload)
                await writer.drain()
                line = await reader.readuntil(b"\n")
            finally:
                writer.close()
                with suppress(ConnectionError):
                    await writer.wait_closed()
    except ConnectionRefusedError as exc:
        raise GameOffline("not_listening", f"No Upload Labs mod listening on 127.0.0.1:{port}.") from exc
    except TimeoutError as exc:
        raise WireError("timeout", "The game did not respond within eight seconds.") from exc
    except asyncio.LimitOverrunError as exc:
        raise WireError("response_too_large", "The game response exceeds the 16 MiB limit.") from exc
    except (OSError, asyncio.IncompleteReadError) as exc:
        raise WireError("connection_lost", "The connection to the game was interrupted.") from exc
    try:
        reply = strict_json(line)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise WireError("invalid_reply", "Expected valid UTF-8 JSON with game numeric types.") from exc
    if not isinstance(reply, dict) or reply.get("protocol") != PROTOCOL:
        raise WireError("protocol_mismatch", "Check the selected port and installed bridge version.")
    if isinstance(error := reply.get("error"), dict):
        code = str(error.get("code", "invalid_reply"))
        if code == "unknown_method" and method in OPTIONAL_METHODS:
            raise WireError(
                "upgrade_required",
                f"The running mod does not support {method}. "
                "Install the mod ZIP from the same build as the Python wheel and restart Upload Labs.",
            )
        raise WireError(code, str(error.get("message", "The bridge rejected this operation.")))
    result = reply.get("result")
    if not isinstance(result, dict):
        raise WireError("invalid_reply", f"Missing object in the response to {method}.")
    if model := MODELS.get(method):
        try:
            model.model_validate(result)
        except ValidationError as exc:
            issue = exc.errors(include_input=False)[0]
            raise WireError(
                "adapter_incompatible", f"{method} returned invalid {issue['loc']}: {issue['msg']}"
            ) from exc
    if method in {"get_node", "get_resource_info"}:
        expected = params.get("node_id" if method == "get_node" else "resource_id")
        if result.get("id") != expected:
            raise WireError("adapter_incompatible", f"{method} returned the wrong object identity.")
    return result


async def request(method: str, **params: object) -> dict[str, Any]:
    return await request_at(game_port(), method, **params)
