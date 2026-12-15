"""Probe the raw loopback bridge in adapter tests and capture benchmarks."""

import asyncio
import json


class WireError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code = code


async def request_at(port, method, **params):
    payload = json.dumps({"protocol": "upload-labs/1", "method": method, **params}, allow_nan=False).encode()
    async with asyncio.timeout(8):
        reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=16 * 1024**2)
        try:
            writer.write(payload + b"\n")
            await writer.drain()
            reply = json.loads(await reader.readuntil(b"\n"))
        finally:
            writer.close()
            await writer.wait_closed()
    assert reply["protocol"] == "upload-labs/1"
    if error := reply.get("error"):
        raise WireError(error["code"], error["message"])
    return reply["result"]
