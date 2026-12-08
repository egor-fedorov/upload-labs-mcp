"""Small stdio client that measures the serialized JSON-RPC response, including its envelope."""

import asyncio
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path


class Client:
    def __init__(self, process):
        self.process = process
        self.seq = 0

    async def send(self, method, params, notify=False):
        self.seq += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            message["id"] = self.seq
        start = time.perf_counter()
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        await self.process.stdin.drain()
        if notify:
            return
        async with asyncio.timeout(12):
            while raw := await self.process.stdout.readline():
                value = json.loads(raw)
                if value.get("id") == self.seq:
                    if "error" in value:
                        raise RuntimeError(value["error"])
                    return value["result"], len(raw), (time.perf_counter() - start) * 1000
            raise RuntimeError("MCP server closed stdout")

    async def call(self, name, **options):
        return await self.send("tools/call", {"name": name, "arguments": options})


@asynccontextmanager
async def stdio(project, port):
    process = await asyncio.create_subprocess_exec(
        str(Path(sys.executable).with_name("upload-labs-mcp")),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        limit=1024 * 1024,
        env={
            **os.environ,
            "XDG_DATA_HOME": str(project),
            "UPLOAD_LABS_MCP_PORT": str(port),
            "UPLOAD_LABS_MCP_STEAM_ROOT": str(project / "Steam"),
        },
    )
    client = Client(process)
    try:
        await client.send(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "graph-benchmark", "version": "1"},
            },
        )
        await client.send("notifications/initialized", {}, notify=True)
        yield client
    finally:
        assert process.stdin is not None
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 4)
        except TimeoutError:
            process.kill()
            await process.wait()
