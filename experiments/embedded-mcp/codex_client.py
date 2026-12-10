"""Verify Codex's HTTP transport on the synthetic desktop without starting a model turn."""

import asyncio
import json


async def check_codex(url, cwd, expected_tools=None):
    process = await asyncio.create_subprocess_exec(
        "codex",
        "app-server",
        "--stdio",
        "-c",
        f'mcp_servers={{factory_probe={{url="{url}"}}}}',
        cwd=cwd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=1024 * 1024,
    )
    seq = 0

    async def send(method, params=None, *, notification=False):
        nonlocal seq
        seq += 1
        msg = {"method": method, "params": params or {}}
        if not notification:
            msg["id"] = seq
        assert process.stdin and process.stdout
        process.stdin.write(json.dumps(msg).encode() + b"\n")
        await process.stdin.drain()
        if notification:
            return
        async with asyncio.timeout(18):
            while line := await process.stdout.readline():
                row = json.loads(line)
                if row.get("id") == seq and "method" not in row:
                    if "error" in row:
                        raise RuntimeError(f"{method}: {row['error']}")
                    return row["result"]
        raise RuntimeError("Codex exited before replying")

    try:
        await send(
            "initialize",
            {
                "clientInfo": {"name": "factory_probe", "version": "1"},
                "capabilities": {"experimentalApi": True},
            },
        )
        await send("initialized", notification=True)
        name = "factory_probe"
        listing = await send("mcpServerStatus/list", {"serverName": name, "detail": "toolsAndAuthOnly"})
        entry = next(row for row in listing["data"] if row["name"] == name)
        assert set(entry["tools"]) == (expected_tools or {"get_status", "list_groups", "probe_capture"})
        thread = await send(
            "thread/start",
            {"cwd": str(cwd), "ephemeral": True, "sandbox": "read-only", "approvalPolicy": "never"},
        )
        reply = await send(
            "mcpServer/tool/call",
            {"threadId": thread["thread"]["id"], "server": name, "tool": "list_groups", "arguments": {}},
        )
        assert not reply.get("isError"), reply["content"]
        count = sum(row["node_count"] for row in reply["structuredContent"]["categories"])
        assert count == 4, count
        return count
    finally:
        if process.returncode is None:
            assert process.stdin
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 3)
            except TimeoutError:
                process.kill()
                await process.wait()
