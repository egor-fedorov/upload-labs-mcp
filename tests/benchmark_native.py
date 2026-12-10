"""Measure standalone HTTP capture and retained topology on a packaged synthetic desktop."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import statistics
import tempfile
import time
from pathlib import Path

from mcp import Client
from test_integration import ROOT, free_port, prepare_game, run_game, stage


async def call(client, tool, **args):
    start = time.perf_counter_ns()
    reply = await client.call_tool(tool, args)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    if reply.is_error:
        raise RuntimeError(f"{tool}: {reply.structured_content}")
    data = reply.structured_content["data"]
    return data, elapsed


async def sample(client, project, shape, size):
    await stage(project, f"bench {shape} {size}")
    ref, capture_wall = await call(client, "snapshot", budget="extended")
    assert ref["node_count"] == size
    summary, first = await call(client, "query_graph", mode="summary", snapshot_id=ref["snapshot_id"])
    repeat = []
    for _ in range(5):
        _, wall = await call(client, "query_graph", mode="summary", snapshot_id=ref["snapshot_id"])
        repeat.append(wall)
    before = time.perf_counter_ns()
    page, first_page = await call(
        client, "query_graph", mode="topology", snapshot_id=ref["snapshot_id"], max_nodes=500, max_edges=2000
    )
    selected = page["examined_nodes"]
    partial = page["limits_hit"]
    assert selected == min(500, size)
    assert ("max_nodes" in partial) == (size > 500)
    pages = 1
    records = list(page["records"])
    while cursor := page["next_cursor"]:
        page, _ = await call(client, "query_graph", cursor=cursor)
        records.extend(page["records"])
        pages += 1
    topology_wall = (time.perf_counter_ns() - before) / 1e6
    if size <= 500:
        assert sum(r["kind"] == "component_member" for r in records) == size
        if shape == "ring":
            assert any(r["kind"] == "cycle_member" for r in records)
    else:
        assert not any(r["kind"] == "component_member" for r in records)
    await call(client, "snapshot", action="release", snapshot_id=ref["snapshot_id"])
    return {
        "shape": shape,
        "nodes": size,
        "ports": summary["observed_ports"],
        "edges": ref["connection_count"],
        "capture_ms": ref["capture_us"] / 1000,
        "capture_http_ms": round(capture_wall, 3),
        "first_summary_ms": round(first, 3),
        "repeat_summary_median_ms": round(statistics.median(repeat), 3),
        "topology_nodes": selected,
        "limits_hit": partial,
        "topology_first_page_ms": round(first_page, 3),
        "topology_total_ms": round(topology_wall, 3),
        "records": len(records),
        "pages": pages,
    }


async def run(project):
    prepare_game(project)
    (project / "desktop.gd").rename(project / "fixture_base.gd")
    shutil.copyfile(ROOT / "tests/benchmark_fixture.gd", project / "desktop.gd")
    port = free_port()
    with run_game(project, port):
        await stage(project, "on")
        async with Client(f"http://127.0.0.1:{port}/mcp", read_timeout_seconds=45) as client:
            for shape in ("chain", "ring", "hub"):
                for size in (50, 1000):
                    result = await sample(client, project, shape, size)
                    print(json.dumps(result), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    opts = parser.parse_args()
    os.environ["UPLOAD_LABS_TEST_MOD_ZIP"] = str(opts.zip.resolve())
    print(json.dumps({"zip_sha256": hashlib.sha256(opts.zip.read_bytes()).hexdigest()}), flush=True)
    with tempfile.TemporaryDirectory(prefix="upload-labs-native-bench-") as work:
        asyncio.run(run(Path(work)))


if __name__ == "__main__":
    main()
