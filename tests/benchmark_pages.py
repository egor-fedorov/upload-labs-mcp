"""Measure active-frame handling and actual MCP stdio responses on packaged fixtures."""

import asyncio
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from benchmark_stdio import stdio
from support import GODOT
from test_integration import ROOT, free_port, prepare_game, run_game, stage


async def measure_stdio(project):
    port = free_port()
    with run_game(project, port):
        await stage(project, "on")
        await stage(project, "empty")
        await stage(project, "ring")
        async with stdio(project, port) as client:
            options = {"categories": ["uncategorized"], "include_ports": True}
            sizes = []
            while True:
                result, size, _ = await client.call("get_graph_page", **options)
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


def main():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        prepare_game(project)
        shutil.copy(ROOT / "tests/benchmark_pages.gd", project)
        result = subprocess.run(
            [
                GODOT,
                "--headless",
                "--fixed-fps",
                "60",
                "--path",
                tmp,
                "--script",
                "res://benchmark_pages.gd",
            ],
            capture_output=True,
            text=True,
            env={**os.environ, "XDG_DATA_HOME": tmp},
            timeout=120,
            check=True,
        )
        if "SCRIPT ERROR" in result.stderr or result.stdout.count("Paged:") != 4:
            raise RuntimeError(result.stdout + result.stderr)
        print(result.stdout.strip(), flush=True)
        asyncio.run(measure_stdio(project))


if __name__ == "__main__":
    main()
