"""Measure the packaged post-tick bridge and MCP stdio pipeline on a synthetic scene."""

import argparse
import asyncio
import json
import math
import os
import shutil
import socket
import statistics
import tempfile
import time
from pathlib import Path

from benchmark_stdio import stdio
from test_integration import ROOT, free_port, prepare_game, run_game, stage

from upload_labs_mcp.transport import WireError, request_at

SHAPES = ("chain", "ring", "hub", "overlap")
SIZES = (50, 200, 1000, 5000)
BOUNDED_ERRORS = {"capture_budget_exceeded", "snapshot_too_large", "capture_too_large", "capacity_exceeded"}
LIMIT = 16 * 1024


def elapsed(start):
    return 1000 * (time.perf_counter() - start)


def rss_kib(process):
    status = Path(f"/proc/{process.pid}/status")
    if status.is_file():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return None


async def call(client, name, **args):
    reply, size, wall = await client.call(name, **args)
    assert size <= LIMIT, f"{name} returned {size} bytes"
    body = reply["structuredContent"]
    if reply.get("isError"):
        code = body["error"]["code"]
        if code not in BOUNDED_ERRORS:
            raise RuntimeError(body)
        return None, {"error": code, "ms": round(wall, 2), "bytes": size}
    return body["data"], {"ms": round(wall, 2), "bytes": size}


async def measure_bridge(port, scope):
    start = time.perf_counter()
    async with asyncio.timeout(12):
        receiver, sender = await asyncio.open_connection("127.0.0.1", port, limit=9 * 1024 * 1024)
        try:
            request = {
                "method": "capture_snapshot",
                "protocol": "upload-labs/1",
                **scope,
                "budget": "extended",
            }
            sender.write(json.dumps(request).encode() + b"\n")
            await sender.drain()
            first = await receiver.readexactly(1)
            ttfb = elapsed(start)
            rest = await receiver.readuntil(b"\n")
            drain = elapsed(start) - ttfb
        finally:
            sender.close()
            await sender.wait_closed()
    wire = first + rest
    envelope = json.loads(wire)
    timings = {"ttfb_ms": round(ttfb, 2), "read_tail_ms": round(drain, 2), "bytes": len(wire)}
    if "error" in envelope:
        code = envelope["error"]["code"]
        assert code in BOUNDED_ERRORS, envelope
        return {**timings, "error": code}
    doc = envelope["result"]
    return {
        **timings,
        "capture_ms": round(doc["capture_us"] / 1000, 2),
        "encode_ms": round(doc["serialize_us"] / 1000, 2),
        "nodes": len(doc["nodes"]),
        "connections": len(doc["connections"]),
    }


async def slow_reader(port, fast):
    # A small advertised receive buffer and an undrained stream exercise the
    # bridge's partial writes while an unrelated MCP client reads game status.
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    sock.setblocking(False)
    await asyncio.get_running_loop().sock_connect(sock, ("127.0.0.1", port))
    receiver, sender = await asyncio.open_connection(sock=sock, limit=4096)
    try:
        sender.write(b'{"protocol":"upload-labs/1","method":"get_graph"}\n')
        await sender.drain()
        await asyncio.wait_for(receiver.readexactly(1), 8)
        reply, _, wait = await fast.call("get_status")
        assert reply["structuredContent"]["status"] == "ready", reply
        return round(wait, 2)
    finally:
        sender.close()
        await sender.wait_closed()


async def local_admission(port, key):
    reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=1024 * 1024)
    try:
        body = {"protocol": "upload-labs/1", "method": "capture_snapshot", "node_ids": [key]}
        writer.write(json.dumps(body).encode() + b"\n")
        await writer.drain()
        answer = json.loads(await asyncio.wait_for(reader.readline(), 8))
        if "error" in answer:
            assert answer["error"]["code"] in BOUNDED_ERRORS, answer
            return False
        assert len(answer["result"]["nodes"]) == 1
        return True
    finally:
        writer.close()
        await writer.wait_closed()


async def active_budget(project, port, keys):
    result = {}
    for readers in (1, 2):
        successes = 0
        await stage(project, "bench profile_start")
        for _ in range(20):
            batch = await asyncio.gather(*(local_admission(port, k) for k in keys[:readers]))
            successes += sum(batch)
        samples = sorted((await stage(project, "bench profile_end"))["active_us"])
        assert samples, "No active capture ticks were measured"
        result[f"{readers}_readers"] = {
            "ticks": len(samples),
            "requests": 20 * readers,
            "successful": successes,
            "active_tick_p95_ms": round(samples[math.ceil(0.95 * len(samples)) - 1] / 1000, 3),
        }
    return result


async def watch(client, scope):
    initial = rss_kib(client.process)
    data, start = await call(
        client,
        "observe",
        action="start",
        scope=scope,
        interval_seconds=0.25,
        duration_seconds=3,
        max_samples=3,
    )
    if data is None:
        return start
    for _ in range(20):
        await asyncio.sleep(0.2)
        report, read = await call(client, "observe", action="read", watch_id=data["watch_id"])
        if report["status"] == "stopped":
            break
    else:
        raise AssertionError("Finite watch exceeded its duration")
    final = rss_kib(client.process)
    return {
        "start_ms": start["ms"],
        "samples": report["samples"],
        "missed": report["missed"],
        "reason": report.get("reason"),
        "page_bytes": read["bytes"],
        "rss_delta_kib": None if initial is None or final is None else final - initial,
    }


async def measure(project, port, shape, count, clients):
    controls = await stage(project, f"bench {shape} {count}")
    wide = {"detail": "detailed"}
    if controls["group_ids"]:
        wide["group_ids"] = controls["group_ids"]
    small = {"node_ids": [controls["local_id"]], "detail": "detailed"}
    bridge = await measure_bridge(port, wide)
    if "error" not in bridge:
        assert bridge["nodes"] >= count, (count, bridge)
    # A full extended capture may legitimately exceed either admission or byte limits.
    full, full_stats = await call(clients[0], "snapshot", scope=wide, budget="extended")
    if full:
        assert full["node_count"] >= count
    held = []
    summary = {}
    for readers in (1, 2):
        start = time.perf_counter()
        replies = await asyncio.gather(*(call(c, "snapshot", scope=small) for c in clients[:readers]))
        assert all(data is None or data["node_count"] == 1 for data, _ in replies)
        summary[f"local_{readers}_readers"] = {
            "batch_ms": round(elapsed(start), 2),
            "calls": [s for _, s in replies],
        }
        held.extend((client, data) for client, (data, _) in zip(clients, replies) if data)
    if held:
        client, handle = held[0]
        repeated = []
        for _ in range(6):
            result, stats = await call(
                client, "query_graph", mode="summary", snapshot_id=handle["snapshot_id"]
            )
            assert result["selected_nodes"] == 1
            repeated.append(stats["ms"])
        summary["retained_first_ms"] = repeated[0]
        summary["retained_repeat_median_ms"] = round(statistics.median(repeated[1:]), 2)
    if count == 50 and shape in {"chain", "ring"}:
        summary["observation"] = await watch(clients[0], small)
    if count == 1000 and shape == "hub":
        summary["slow_reader_status_ms"] = await slow_reader(port, clients[1])
    if count == 1000 and shape in {"ring", "hub", "overlap"}:
        summary["normal_capture_profile"] = await active_budget(
            project, port, [controls["local_id"], controls["second_id"]]
        )
    print(
        json.dumps(
            {"shape": shape, "nodes": count, "wide_bridge": bridge, "wide_mcp": full_stats, **summary}
        ),
        flush=True,
    )
    return bool(held)


async def frame_profile(project, port, *, compare_old=False):
    """Time the real post-tick callback, including refusals, on category-filtered frames."""
    categories = ["hacking"]
    for frame_count in (20, 80):
        controls = await stage(project, f"bench frames 1000 {frame_count}")
        graph = await request_at(port, "get_detailed_graph", categories=categories, include_neighbors=True)
        reference_nodes = sorted(n["id"] for n in graph["nodes"])
        expected_groups = {key: sorted(ids) for key, ids in controls["expected_groups"].items()}
        assert len(reference_nodes) - len(graph["external_node_ids"]) == 12
        for budget in ("normal", "extended"):
            failures = {}
            await stage(project, "bench profile_start")
            for _ in range(20):
                try:
                    doc = await request_at(
                        port, "capture_snapshot", categories=categories, include_neighbors=True, budget=budget
                    )
                except WireError as exc:
                    if exc.code not in BOUNDED_ERRORS or (budget == "extended" and not compare_old):
                        raise
                    failures[exc.code] = failures.get(exc.code, 0) + 1
                else:
                    assert sorted(n["id"] for n in doc["nodes"]) == reference_nodes
                    assert doc["connections"] == graph["connections"]
                    assert {g["id"]: sorted(g["members"]) for g in doc["groups"]} == expected_groups
            active = sorted((await stage(project, "bench profile_end"))["active_us"])
            assert len(active) == 20
            print(
                json.dumps(
                    {
                        "shape": "category_frames",
                        "windows": 1000,
                        "frames": frame_count,
                        "selected": 12,
                        "budget": budget,
                        "samples": len(active),
                        "failures": failures,
                        "active_tick_p50_ms": statistics.median(active) / 1000,
                        "active_tick_p95_ms": active[math.ceil(0.95 * len(active)) - 1] / 1000,
                    }
                ),
                flush=True,
            )


async def run(project, full, frames_only):
    port = free_port()
    checks = (
        [(s, n) for s in SHAPES for n in SIZES]
        if full
        else [("chain", 50), ("ring", 200), ("hub", 1000), ("overlap", 5000)]
    )
    exercised = False
    with run_game(project, port):
        await stage(project, "on")
        await frame_profile(project, port, compare_old=frames_only)
        if frames_only:
            return
        for shape in SHAPES:
            # Release retained snapshots and watchers between independent topologies.
            async with stdio(project, port) as first, stdio(project, port) as second:
                for s, n in checks:
                    if s == shape:
                        exercised |= await measure(project, port, s, n, [first, second])
    if not exercised:
        raise RuntimeError("No one-node normal capture completed on any topology")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--quick", action="store_true", help="four representative shape/size pairs (default)")
    modes.add_argument("--full", action="store_true", help="all sixteen shape/size pairs")
    modes.add_argument(
        "--frames", action="store_true", help="compare category-filtered frame capture in old and new builds"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        prepare_game(project)
        (project / "desktop.gd").rename(project / "fixture_base.gd")
        shutil.copyfile(ROOT / "tests/benchmark_fixture.gd", project / "desktop.gd")
        print(
            "Godot tick-copy + worker JSON serialization, TCP time to first byte/read tail, "
            "raw MCP stdio wall/bytes, cached analysis and finite sampling. Times in ms. "
            f"ZIP={os.environ.get('UPLOAD_LABS_TEST_MOD_ZIP', '(source tree)')}",
            flush=True,
        )
        asyncio.run(run(project, args.full, args.frames))


if __name__ == "__main__":
    main()
