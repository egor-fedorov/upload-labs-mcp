"""Exercise a Godot MCP endpoint with the official SDK as the client only."""

import argparse
import asyncio
import json
import math
import os
import runpy
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from zipfile import ZipFile

from codex_client import check_codex
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from upload_labs_mcp.contracts import Groups, SnapshotDoc, Status
from upload_labs_mcp.history import History

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIXTURE = runpy.run_path(str(ROOT / "tests/test_integration.py"))
NAMESPACE = "ReleaseQA-EmbeddedMCP"
PORT_FILE = "embedded-mcp-probe.port"
ARCHIVE = "embedded-mcp-snapshot.json"


async def tool(client, name):
    reply = await client.call_tool(name, {})
    assert not reply.is_error, reply.content
    data = reply.structured_content
    assert data == json.loads(reply.content[0].text)
    return data


async def endpoint(data, log, timeout):
    path = data / PORT_FILE
    try:
        async with asyncio.timeout(timeout):
            while not path.exists() or not (port := path.read_text().strip()):
                await asyncio.sleep(0.05)
    except TimeoutError:
        # Show loader diagnostics without printing the contents of the private profile.
        lines = log.read_text(errors="replace").splitlines() if log.exists() else []
        raise RuntimeError(f"No HTTP endpoint. Loader log tail: {lines[-12:]}") from None
    return f"http://127.0.0.1:{int(port)}/mcp"


def mark(data, scope):
    data.mkdir(parents=True, exist_ok=True)
    (data / PORT_FILE).unlink(missing_ok=True)
    (data / "embedded-mcp-probe.json").write_text(json.dumps(scope))


async def handshake(url, mode):
    async with Client(url, mode=mode, read_timeout_seconds=6) as client:
        assert {item.name for item in (await client.list_tools()).tools} == {
            "get_status",
            "list_groups",
            "probe_capture",
        }
        status = await tool(client, "get_status")
        Status.model_validate(status)
        return client.protocol_version, status


def check_older_http(url):
    endpoint = urlsplit(url)
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    revision = "2025-03-26"

    def post(msg, **extra):
        connection = HTTPConnection(endpoint.hostname or "127.0.0.1", endpoint.port, timeout=3)
        try:
            connection.request("POST", endpoint.path, json.dumps({"jsonrpc": "2.0", **msg}), headers | extra)
            reply = connection.getresponse()
            body = reply.read()
            return reply.status, json.loads(body) if body else {}
        finally:
            connection.close()

    init = {
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": revision,
            "clientInfo": {"name": "probe", "version": "1"},
            "capabilities": {},
        },
    }
    assert post(init, Origin="https://example.invalid")[0] == 403
    status, reply = post(init)
    assert status == 200 and reply["result"]["protocolVersion"] == revision
    assert post({"method": "notifications/initialized"})[0] == 202
    status, reply = post({"id": 2, "method": "tools/call", "params": {"name": "get_status", "arguments": {}}})
    assert status == 200 and json.loads(reply["result"]["content"][0]["text"])["status"] == "loading"
    return revision


async def replay(work, source, expected):
    """Open Godot's archive with the shipped reader, then reopen its export in a fresh Godot process."""
    doc = json.loads(source.read_bytes())
    SnapshotDoc.model_validate(doc)
    history = History(state_dir=work / "state")
    directory = history.archive_dir()
    directory.mkdir(parents=True)
    key = "a" * 32
    shutil.copyfile(source, directory / (key + ".json"))
    ref = history.open(key)
    saved = history.save(ref["snapshot_id"], "Godot feasibility")
    reader = work / "standalone"
    reader.mkdir()
    (reader / "project.godot").write_text('config_version=5\n[application]\nconfig/name="MCP replay"\n')
    shutil.copyfile(HERE / "replay.gd", reader / "replay.gd")
    params = StdioServerParameters(
        command="godot",
        args=[
            "--headless",
            "--no-header",
            "--path",
            str(reader),
            "--script",
            "res://replay.gd",
            "--",
            str(directory / (saved["archive_id"] + ".json")),
        ],
        env={"XDG_DATA_HOME": str(work / "data"), "APPDATA": str(work / "data")},
    )
    async with Client(stdio_client(params), read_timeout_seconds=5) as client:
        assert [item.name for item in (await client.list_tools()).tools] == ["archive_summary"]
        row = await tool(client, "archive_summary")
        assert all(row[field] == expected[field] for field in ("selected", "connections", "tick", "phase"))
        assert row["session_id"] == ref["session_id"]
    return {"selected": row["selected"], "connections": row["connections"], "phase": row["phase"]}


async def fixture(work, *, codex=False):
    game = work / "fixture"
    game.mkdir()
    FIXTURE["prepare_game"](game)
    data = game / FIXTURE["ROAMING"] / "Upload Labs"
    mark(data, {})
    shutil.copyfile(HERE / "probe.gd", game / "probe.gd")
    desktop = game / "desktop.gd"
    insert = "\troot.add_child(bridge)"
    setup = (
        '\n\tvar probe := preload("res://probe.gd").new()\n\tprobe.adapter = bridge\n\troot.add_child(probe)'
    )
    text = desktop.read_text()
    assert text.count(insert) == 1
    desktop.write_text(text.replace(insert, insert + setup))
    stage = FIXTURE["stage"]
    with FIXTURE["run_game"](game, FIXTURE["free_port"]()):
        await stage(game, "on")
        url = await endpoint(data, game / "godot.log", 5)
        handshakes = {"raw_http": check_older_http(url)}
        for mode in ("auto", "legacy"):
            protocol, status = await handshake(url, mode)
            assert status["status"] == "loading"
            handshakes[mode] = protocol
        async with Client(url, read_timeout_seconds=6) as client:
            loading = await client.call_tool("list_groups", {})
            assert loading.is_error and loading.structured_content["error"]["code"] == "scene_loading"
            await stage(game, "empty")
            await stage(game, "branch")
            assert (await tool(client, "get_status"))["status"] == "ready"
            groups = Groups.model_validate(await tool(client, "list_groups"))
            assert sum(g.node_count for g in groups.categories) == 4
            codex_count = await check_codex(url, game) if codex else None
            first = await tool(client, "probe_capture")
            assert (first["phase"], first["selected"], first["connections"], first["removed"]) == (
                "post_tick",
                4,
                2,
                None,
            )
            before = json.loads((data / ARCHIVE).read_bytes())
            await stage(game, "disconnect")
            second = await tool(client, "probe_capture")
            assert second["tick"] > first["tick"] and second["connections"] == 1
            assert len(second["removed"]) == 1 and second["removed"][0] in before["connections"]
            names = {node["id"]: node["name"] for node in before["nodes"]}
            wire = second["removed"][0]
            assert (names[wire["from"]["node_id"]], names[wire["to"]["node_id"]]) == ("Source", "Right")
            await stage(game, "empty")
            await stage(game, "recipe")
            await stage(game, "rare_numbers")
            last = await tool(client, "probe_capture")
            assert last["removed"] is None
            doc = SnapshotDoc.model_validate_json((data / ARCHIVE).read_bytes())
            ports = next(n for n in doc.nodes if n.name == "Crafter").ports
            assert ports
            port = ports[0]
            assert port.metrics["count"].exact == "9007199254740993"
            assert port.metrics["production"].state == "non_finite"
        await stage(game, "off")
        async with asyncio.timeout(3):
            while (data / PORT_FILE).exists():
                await asyncio.sleep(0.03)
        with socket.socket() as sock:
            assert sock.connect_ex(("127.0.0.1", int(url.split(":")[-1].split("/")[0]))) != 0
    return {
        "sdk": version("mcp"),
        "protocols": handshakes,
        "branch_edges": [2, 1],
        "removed_wire": "Source -> Right",
        "codex_fixture_nodes": codex_count,
        "exact_metric": port.metrics["count"].exact,
        "offline_replay": await replay(work, data / ARCHIVE, last),
    }


@contextmanager
def copied_game(work, steam, runtime, proton):
    helper = runpy.run_path(str(ROOT / "scripts/real_game_smoke.py"))
    app, mod = helper["APP"], helper["MOD"]
    released = steam / f"steamapps/workshop/content/{app}/3852842754/{mod}.zip"
    opts = SimpleNamespace(
        steam=steam, prefix=None, zip=released, demo=False, probe=False, workshop=False, subscribed_item=None
    )
    prefix, data, mods, _ = helper["setup"](work, opts)
    mark(data, {"categories": ["hacking"], "include_neighbors": True})
    with ZipFile(released) as archive:
        manifest = json.loads(archive.read(f"mods-unpacked/{mod}/manifest.json"))
    manifest.update(namespace="ReleaseQA", name="EmbeddedMCP", dependencies=[mod])
    with ZipFile(mods / (NAMESPACE + ".zip"), "w") as archive:
        archive.writestr(f"mods-unpacked/{NAMESPACE}/manifest.json", json.dumps(manifest))
        archive.write(HERE / "probe.gd", f"mods-unpacked/{NAMESPACE}/mod_main.gd")
    game = steam / "steamapps/common/Upload Labs"
    log = work / "game.log"
    command = [
        runtime,
        "--verb=waitforexitandrun",
        "--",
        proton,
        "waitforexitandrun",
        "./Upload Labs.exe",
        "--headless",
        "--audio-driver",
        "Dummy",
        "--max-fps",
        "60",
        "--quit-after",
        "4800",
        f"--mods-path=Z:{mods}",
        "--log-file",
        f"Z:{log}",
    ]
    env = dict(
        os.environ,
        STEAM_COMPAT_DATA_PATH=str(prefix),
        STEAM_COMPAT_CLIENT_INSTALL_PATH=str(steam),
        STEAM_COMPAT_INSTALL_PATH=str(game),
        SteamAppId=app,
        SteamGameId=app,
        WINEDEBUG="-all",
    )
    with (work / "launcher.log").open("w") as output:
        proc = subprocess.Popen(
            command, cwd=game, env=env, stdout=output, stderr=output, start_new_session=True
        )
        try:
            yield data, log
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(8)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            for base in ("files", "dist"):
                wineserver = proton.resolve().parent / base / "bin/wineserver"
                if wineserver.is_file():
                    subprocess.run(
                        [runtime, "--verb=waitforexitandrun", "--", wineserver, "-w"],
                        cwd=game,
                        env=dict(env, WINEPREFIX=str(prefix / "pfx")),
                        stdout=output,
                        stderr=output,
                        timeout=20,
                        check=True,
                    )
                    break


async def real_game(work, steam, runtime, proton):
    with copied_game(work, steam, runtime, proton) as (data, log):
        url = await endpoint(data, log, 50)
        async with Client(url, read_timeout_seconds=6) as client:
            async with asyncio.timeout(35):
                while True:
                    status = await tool(client, "get_status")
                    if status["status"] == "ready":
                        groups = Groups.model_validate(await tool(client, "list_groups"))
                        count = next((g.node_count for g in groups.categories if g.id == "hacking"), 0)
                        if count:
                            break
                    await asyncio.sleep(0.2)
            version_ = client.protocol_version
            assert status["supports_snapshots"]
            successes = []
            refused = 0
            for _ in range(20):
                started = time.perf_counter_ns()
                reply = await client.call_tool("probe_capture", {})
                elapsed = (time.perf_counter_ns() - started) // 1000
                result = reply.structured_content
                if reply.is_error:
                    assert result["error"]["code"] == "capture_budget_exceeded", result
                    refused += 1
                    continue
                assert result["phase"] == "post_tick" and result["selected"] == count
                if successes:
                    assert result["tick"] > successes[-1]["tick"]
                    assert result["removed"] == [] and result["connections"] == successes[-1]["connections"]
                successes.append({**result, "roundtrip_us": elapsed})
            assert len(successes) >= 2, (
                f"Only {len(successes)} successful normal-budget captures on this save"
            )
            last = successes[-1]
    timings = {}
    for field in ("capture_us", "summary_us", "roundtrip_us"):
        ordered = sorted(row[field] for row in successes)
        timings[field] = {f"p{p}": ordered[math.ceil(p / 100 * len(ordered)) - 1] for p in (50, 95)}
    return {
        "sdk": version("mcp"),
        "protocol": version_,
        "game": status["game_version"],
        "hacking_nodes": count,
        "edges": last["connections"],
        "normal_captures": len(successes),
        "budget_refusals": refused,
        "timings": timings,
        "offline_replay": await replay(work, data / ARCHIVE, last),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--codex", action="store_true", help="Also test the installed Codex CLI on the fixture."
    )
    mode.add_argument(
        "--real-game", action="store_true", help="Run the installed Windows game on a copied profile."
    )
    parser.add_argument("--steam", type=Path, default=Path.home() / ".local/share/Steam")
    parser.add_argument("--runtime", type=Path)
    parser.add_argument(
        "--proton", type=Path, default=Path("/usr/share/steam/compatibilitytools.d/proton-cachyos-slr/proton")
    )
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="upload-labs-embedded-") as directory:
        work = Path(directory)
        if options.real_game:
            runtime = (
                options.runtime or options.steam / "steamapps/common/SteamLinuxRuntime_4/_v2-entry-point"
            )
            report = asyncio.run(real_game(work, options.steam, runtime, options.proton))
        else:
            report = asyncio.run(fixture(work, codex=options.codex))
    print(json.dumps(report, indent=2))
