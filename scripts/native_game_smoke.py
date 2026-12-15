"""Public HTTP MCP rehearsal and capture measurements for a disposable Upload Labs profile."""

import asyncio
import json
import statistics
import subprocess
import time
from functools import partial

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from real_game_smoke import capture_demo, check_resource_map, read_records, read_tool


def stats(times):
    ordered = sorted(times)
    return {
        "p50_ms": round(statistics.median(ordered) / 1000, 3) if ordered else None,
        "p95_ms": round(ordered[(95 * len(ordered) - 1) // 100] / 1000, 3) if ordered else None,
    }


async def measure(client, scope, expected):
    async def sample():
        start = time.perf_counter_ns()
        reply = await client.call_tool("snapshot", {"scope": scope, "budget": "normal"})
        wall_us = (time.perf_counter_ns() - start) // 1000
        data = reply.structured_content
        if reply.is_error:
            if data["error"]["code"] != "capture_budget_exceeded":
                raise RuntimeError(f"Unexpected capture error: {data}")
            return None
        ref = data["data"]
        assert ref["node_count"] == expected["node_count"]
        assert ref["connection_count"] == expected["connection_count"] and ref["phase"] == "post_tick"
        await read_tool(client, "snapshot", action="release", snapshot_id=ref["snapshot_id"])
        return ref["capture_us"], wall_us

    for _ in range(3):
        await sample()
    batches = []
    for _ in range(3):
        capture = []
        wall = []
        for _ in range(20):
            result = await sample()
            if result:
                capture.append(result[0])
                wall.append(result[1])
        batches.append(
            {"attempts": 20, "accepted": len(capture), "collection": stats(capture), "http": stats(wall)}
        )
    return batches


async def rehearse(proc, log, settings, opts, action):
    port = json.loads(settings.read_text())["port"]
    url = f"http://127.0.0.1:{port}/mcp"
    async with asyncio.timeout(60):
        while proc.poll() is None:
            messages = log.read_text(errors="replace") if log.exists() else ""
            if f"UploadLabsMCP: listening on 127.0.0.1:{port}" in messages:
                break
            if "SCRIPT ERROR" in messages:
                raise RuntimeError(f"Game loader failed: {messages[-3000:]}")
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError(f"The game stopped before publishing its endpoint. Inspect {log}.")
    async with Client(url, read_timeout_seconds=20) as client:
        read = partial(read_tool, client)
        pages = partial(read_records, client)
        async with asyncio.timeout(40):
            while True:
                status = await read("get_status")
                if status["status"] == "ready":
                    groups = await read("list_groups")
                    if any(g["id"] == "hacking" and g["node_count"] for g in groups["categories"]):
                        break
                await asyncio.sleep(0.2)
        assert status["supports_snapshots"] is True
        scope = {"categories": ["hacking"], "include_neighbors": True}
        raw = await read("get_graph", categories=["hacking"], include_neighbors=True, include_ports=True)
        if opts.probe or opts.demo:
            selected = {n["id"] for n in raw["nodes"] if n["category"] == "hacking"}
            wire = next(
                w
                for w in raw["connections"]
                if w["from"]["node_id"] in selected and w["to"]["node_id"] in selected
            )
            if opts.demo:
                await action("frame_wire", source_id=wire["from"]["node_id"], target_id=wire["to"]["node_id"])
                await asyncio.sleep(4)
                async with asyncio.timeout(30):
                    while (await action("check_toast"))["visible"]:
                        await asyncio.sleep(0.5)
        base = await read("snapshot", scope=scope, budget="extended")
        if opts.demo:
            await capture_demo(opts.demo, settings.parent, raw, wire, base, read, pages, action)
            await action("quit")
            return {"demo": str(opts.demo)}
        await read("snapshot", action="save", snapshot_id=base["snapshot_id"], name="Native acceptance")
        reference = base["snapshot_id"]
        frozen = await read("query_graph", mode="summary", snapshot_id=reference)
        resources = await pages("query_graph", {"mode": "resources", "snapshot_id": reference})
        resource_check = await check_resource_map(raw, resources, reference, pages)
        results = {
            "protocol": client.protocol_version,
            "game_version": status["game_version"],
            "mod_version": status["mod_version"],
            "hacking": {
                k: frozen[k] for k in ("selected_nodes", "external_nodes", "observed_ports", "connections")
            },
            "resources": resource_check,
        }
        if opts.measure_hacking:
            results["normal_batches"] = await measure(client, scope, base)
        if opts.probe:
            source, target = wire["from"], wire["to"]
            await action(
                "disconnect",
                node_id=source["node_id"],
                port_id=source["port_id"],
                target_id=target["port_id"],
            )
        after = await read("snapshot", scope=scope, budget="extended")
        difference = await pages("compare_snapshots", {"before": reference, "after": after["snapshot_id"]})
        if opts.probe:
            assert any(
                r["kind"] == "connection_removed" and r["from"] == source and r["to"] == target
                for r in difference
            )
        results["change_kinds"] = sorted({r["kind"] for r in difference})
        results["finding_count"] = len(await pages("diagnose", {"snapshot_id": after["snapshot_id"]}))
        archives = await read("list_archives", query="native acceptance")
        entry = archives["records"][0]
        reopened = await read("snapshot", action="open", archive_id=entry["archive_id"])
        assert reopened["source"] == "imported"
        assert (
            await pages("query_graph", {"mode": "resources", "snapshot_id": reopened["snapshot_id"]})
            == resources
        )
        results["replayed_resource_rows"] = len(resources)
    if opts.probe:
        cfg = (await action("prepare_client"))["config"]
        installed = settings.parent / "upload-labs-mcp/clients/linux-x86_64-v1"
        archives_path = settings.parent / "upload-labs-mcp/archives-v2"
        assert cfg == {
            "command": "/bin/sh",
            "args": [
                str(installed / "launch.sh"),
                str(installed / "analyzer"),
                "--settings",
                str(settings),
                "--archives",
                str(archives_path),
            ],
        }
        check = await asyncio.to_thread(
            subprocess.run,
            [cfg["command"], *cfg["args"], "doctor", "--json"],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        doctor = json.loads(check.stdout)
        assert doctor["code"] == "ready" and doctor["port"] == port
        results["prepared_client_doctor"] = doctor["code"]
        await action("quit")
        await asyncio.to_thread(proc.wait, 20)
        params = StdioServerParameters(**cfg)
        async with Client(stdio_client(params)) as offline:
            assert (await read_tool(offline, "get_status"))["status"] == "offline"
            saved = await read_tool(offline, "snapshot", action="open", archive_id=entry["archive_id"])
            rows = await read_records(
                offline, "query_graph", {"mode": "resources", "snapshot_id": saved["snapshot_id"]}
            )
            assert rows == resources
            results["offline_stdio_resource_rows"] = len(rows)
    return results
