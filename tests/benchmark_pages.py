"""Measure active-frame handling and actual MCP stdio responses on packaged fixtures."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from test_integration import ROOT, free_port, prepare_game, run_game, stage


async def measure_stdio(project):
    port = free_port()
    with run_game(project, port):
        await stage(project, "on")
        await stage(project, "empty")
        await stage(project, "ring")
        proc = await asyncio.create_subprocess_exec(
            str(Path(sys.executable).with_name("upload-labs-mcp")),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=1024 * 1024,
            env={**os.environ, "XDG_DATA_HOME": str(project), "UPLOAD_LABS_MCP_PORT": str(port)},
        )
        seq = 0

        async def send(method, params, notify=False):
            nonlocal seq
            seq += 1
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if not notify:
                message["id"] = seq
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            await proc.stdin.drain()
            if notify:
                return
            async with asyncio.timeout(10):
                while True:
                    raw = await proc.stdout.readline()
                    if not raw:
                        raise RuntimeError("MCP server closed stdout")
                    value = json.loads(raw)
                    if value.get("id") == seq:
                        return value["result"], len(raw)

        try:
            await send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                      "clientInfo": {"name": "page-benchmark", "version": "1"}})
            await send("notifications/initialized", {}, notify=True)
            options = {"categories": ["uncategorized"], "include_ports": True}
            sizes = []
            while True:
                result, size = await send("tools/call", {"name": "get_graph_page", "arguments": options})
                if result.get("isError"):
                    raise RuntimeError(result["content"])
                if size > 16384:
                    raise AssertionError(f"Oversized MCP page: {size} bytes")
                sizes.append(size)
                cursor = result["structuredContent"]["next_cursor"]
                if cursor is None:
                    break
                options = {"cursor": cursor}
            print(f"MCP stdio: 1000 nodes, {len(sizes)} pages, largest JSON-RPC response {max(sizes)} bytes")
        finally:
            proc.stdin.close()
            await proc.wait()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        prepare_game(project)
        shutil.copy(ROOT / "tests/benchmark_pages.gd", project)
        result = subprocess.run(
            ["godot", "--headless", "--fixed-fps", "60", "--path", tmp, "--script", "res://benchmark_pages.gd"],
            capture_output=True, text=True, env={**os.environ, "XDG_DATA_HOME": tmp}, timeout=120, check=True,
        )
        if "SCRIPT ERROR" in result.stderr or result.stdout.count("Paged:") != 4:
            raise RuntimeError(result.stdout + result.stderr)
        print(result.stdout.strip(), flush=True)
        asyncio.run(measure_stdio(project))


if __name__ == "__main__":
    main()
