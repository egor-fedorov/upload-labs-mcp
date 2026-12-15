"""Rehearse the Workshop ZIP against an isolated copy of a Steam/Proton profile."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from steam_vdf import read_vdf

ROOT = Path(__file__).resolve().parents[1]
APP = "3606890"
ROAMING = Path("pfx/drive_c/users/steamuser/AppData/Roaming/Upload Labs")
MOD = "EgorFedorov-UploadLabsMCP"


def setup(work, opts):
    games = opts.steam / "steamapps"
    prefix = work / "steamapps/compatdata" / APP if opts.demo else work / "profile"
    shutil.copytree(opts.prefix or games / "compatdata" / APP, prefix, symlinks=True)
    data = prefix / ROAMING
    if not data.resolve().is_relative_to(work.resolve()) or any(p.is_symlink() for p in data.rglob("*")):
        raise ValueError("The test profile must own its complete Upload Labs data directory.")
    mods = work / "mods"
    mods.mkdir()
    if not opts.subscribed_item:
        shutil.copy2(opts.zip, mods / (MOD + ".zip"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = data / "upload-labs-mcp.json"
    settings.write_text(json.dumps({"enabled": True, "port": port}))
    profile = data / "mod_user_profiles.json"
    profiles: dict = (
        json.loads(profile.read_text())
        if profile.exists()
        else {"current_profile": "default", "profiles": {"default": {"mod_list": {}}}}
    )
    if opts.subscribed_item:
        # Force fresh discovery in the disposable profile even if the player once installed a manual ZIP.
        for saved in profiles["profiles"].values():
            saved["mod_list"].pop(MOD, None)
        (data / "mod_loader_cache.json").unlink(missing_ok=True)
    active = profiles["profiles"][profiles["current_profile"]]["mod_list"]
    for entry in active:
        if entry != MOD and not opts.workshop:
            active[entry]["is_active"] = False
    profile.write_text(json.dumps(profiles))
    if opts.demo:
        (data / "rc-demo.marker").touch()
    if opts.probe or opts.demo:
        (data / "rc-harness.marker").touch()
        namespace = "ReleaseQA-Probe"
        with ZipFile(mods / (namespace + ".zip"), "w") as archive:
            with ZipFile(opts.zip) as artifact:
                manifest = json.loads(artifact.read(f"mods-unpacked/{MOD}/manifest.json"))
            manifest.update(name="Probe", namespace="ReleaseQA", dependencies=[MOD])
            archive.writestr(f"mods-unpacked/{namespace}/manifest.json", json.dumps(manifest))
            archive.write(ROOT / "tests/real_game/probe.gd", f"mods-unpacked/{namespace}/mod_main.gd")
    return prefix, data, mods, settings


async def read_tool(client, tool, **args):
    reply = await client.call_tool(tool, args)
    if reply.is_error:
        raise RuntimeError(f"{tool}: {reply.content}")
    return reply.structured_content.get("data", reply.structured_content)


async def read_records(client, tool, args):
    page = await read_tool(client, tool, **args)
    records = list(page["records"])
    while page["next_cursor"]:
        page = await read_tool(client, tool, cursor=page["next_cursor"])
        records.extend(page["records"])
    return records


async def check_resource_map(graph, totals, snapshot_id, pages):
    """Cross-check the frozen map against physical ports and wires of the undisturbed desktop."""
    ports = {
        (node["id"], port["id"]): port["resource"]
        for node in graph["nodes"]
        for port in node.get("ports", [])
    }
    external = set(graph["external_node_ids"])
    expected = Counter()
    for wire in graph["connections"]:
        source, target = wire["from"], wire["to"]
        a, b = (source["node_id"], source["port_id"]), (target["node_id"], target["port_id"])
        labels = {ports.get(a), ports.get(b)} - {None, ""}
        if len(labels) == 1:
            direction = "incoming" if a[0] in external else "outgoing" if b[0] in external else "internal"
            expected[labels.pop(), direction, a, b] += 1
    observed = Counter()
    port_counts = Counter(ports.values())
    resources = []
    for row in totals:
        resource = row["resource"]
        resources.append(resource)
        assert row["ports"] == port_counts[resource]
        details = await pages(
            "query_graph", {"mode": "resources", "resource": resource, "snapshot_id": snapshot_id}
        )
        directions = Counter()
        for wire in details:
            if wire["kind"] == "connection":
                source, target = wire["from"], wire["to"]
                observed[
                    resource,
                    wire["direction"],
                    (source["node_id"], source["port_id"]),
                    (target["node_id"], target["port_id"]),
                ] += 1
                directions[wire["direction"]] += 1
        for direction in ("incoming", "outgoing", "internal"):
            assert directions[direction] == row[direction + "_connections"]
    assert sorted(resources) == sorted(set(ports.values()) - {None, ""})
    assert observed == expected, (observed, expected)
    coverage = Counter()
    for (_, direction, _, _), count in observed.items():
        coverage[direction] += count
    return {
        "resources": sorted(resources),
        "classified_wires": expected.total(),
        "unclassified_wires": len(graph["connections"]) - expected.total(),
        "directions": dict(coverage),
    }


def subscribed_archive(game, item_id, reference):
    """Require a Steam-installed item in the game's own Workshop library."""
    if not item_id.isascii() or not item_id.isdecimal() or int(item_id) <= 0:
        raise ValueError("Provide the numeric Workshop item ID.")
    workshop = game.resolve().parents[1] / "workshop"
    acf = workshop / f"appworkshop_{APP}.acf"
    try:
        state = read_vdf(acf)["AppWorkshop"]
        manifest = state["WorkshopItemsInstalled"][item_id]["manifest"]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            f"Steam has no installed manifest for item {item_id} in {acf}. Subscribe and let the download finish."
        ) from exc
    archive = workshop / "content" / APP / item_id / (MOD + ".zip")
    if not archive.is_file():
        raise FileNotFoundError(f"Steam's installed item is missing {archive}. Verify the Workshop download.")
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != reference:
        raise RuntimeError(
            f"The Workshop ZIP in {archive} differs from the release. Wait for Steam to finish updating it."
        )
    return archive, manifest


def require_workshop_load(log, archive):
    suffix = "/".join(archive.parts[-5:]) + " loaded."
    lines = log.read_text(errors="replace").replace("\\", "/").splitlines() if log.exists() else []
    matches = [line for line in lines if "SUCCESS ModLoader:" in line and line.endswith("/" + suffix)]
    copies = [
        line
        for line in lines
        if "SUCCESS ModLoader:" in line and line.endswith("/" + archive.name + " loaded.")
    ]
    if len(matches) != 1 or copies != matches:
        raise RuntimeError(
            f"Expected one Mod Loader success record for {archive}, found {copies}. Inspect {log} and verify the installed Workshop item."
        )
    return matches[0]


async def run(work, opts):
    if os.name != "posix":
        raise RuntimeError("The Proton test harness runs on Linux.")
    game = opts.game or opts.steam / "steamapps/common/Upload Labs"
    zip_digest = hashlib.sha256(opts.zip.read_bytes()).hexdigest()
    subscribed = subscribed_archive(game, opts.subscribed_item, zip_digest) if opts.subscribed_item else None
    prefix, data, mods, settings = setup(work, opts)
    if not subscribed:
        # The loader scans Workshop after --mods-path. An installed older copy with
        # the same namespace can replace the candidate's scripts in the virtual FS.
        # Give the copied executable its own Steam library and Workshop content tree.
        source = game
        game = work / "steamapps/common/Upload Labs"
        game.mkdir(parents=True)
        for binary in [source / "Upload Labs.exe", *source.glob("*.dll"), *source.glob("*.pck")]:
            shutil.copy2(binary, game / binary.name)
        workshop = work / "steamapps/workshop/content" / APP
        item = workshop / "3852842754"
        item.mkdir(parents=True)
        candidate = item / (MOD + ".zip")
        (mods / candidate.name).rename(candidate)
        if opts.workshop:
            stock = source.parents[1] / "workshop/content" / APP
            for other in stock.glob("*/*.zip"):
                if other.name != candidate.name:
                    target = workshop / other.relative_to(stock)
                    target.parent.mkdir(exist_ok=True)
                    shutil.copy2(other, target)
    else:
        candidate = subscribed[0]
    log = work / "game.log"
    command = [
        str(opts.runtime),
        "--verb=waitforexitandrun",
        "--",
        str(opts.proton),
        "waitforexitandrun",
        "./Upload Labs.exe",
        *(["--windowed", "--resolution", "1280x720", "--locale", "en"] if opts.demo else ["--headless"]),
        "--audio-driver",
        "Dummy",
        "--max-fps",
        "60",
        "--quit-after",
        "18000",
        f"--mods-path=Z:{mods}",
        "--log-file",
        f"Z:{log}",
    ]
    env = dict(
        os.environ,
        STEAM_COMPAT_DATA_PATH=str(prefix),
        STEAM_COMPAT_CLIENT_INSTALL_PATH=str(opts.steam),
        STEAM_COMPAT_INSTALL_PATH=str(game),
        SteamAppId=APP,
        SteamGameId=APP,
        WINEDEBUG="-all",
    )
    report = {
        "zip_sha256": zip_digest,
        "workshop": opts.workshop,
        "probe": opts.probe,
    }

    async def action(name, **args):
        path = data / "rc-action.json"
        out = data / "rc-response.json"
        out.unlink(missing_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"action": name, **args}))
        tmp.replace(path)
        async with asyncio.timeout(5):
            while not out.exists():
                await asyncio.sleep(0.03)
        reply = json.loads(out.read_text())
        if not reply["ok"]:
            raise RuntimeError(f"Game QA action {name} failed: {reply}")
        return reply

    with (work / "proton.log").open("w") as output:
        proc = subprocess.Popen(
            command, cwd=game, env=env, stdout=output, stderr=output, start_new_session=True
        )
        try:
            from native_game_smoke import rehearse

            report.update(await rehearse(proc, log, settings, opts, action))
            report["candidate_loader_record"] = require_workshop_load(log, candidate)
            print(json.dumps(report, indent=2), flush=True)
            (work / "report.json").write_text(json.dumps(report, indent=2))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(8)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            # Proton can finish writing user.reg after its launcher has exited.
            # Wait on the Wine server for this copied prefix before removing it.
            for relative in ("files/bin/wineserver", "dist/bin/wineserver"):
                wineserver = opts.proton.resolve().parent / relative
                if wineserver.is_file():
                    subprocess.run(
                        [opts.runtime, "--verb=waitforexitandrun", "--", wineserver, "-w"],
                        env={**env, "WINEPREFIX": str(prefix / "pfx")},
                        cwd=game,
                        stdout=output,
                        stderr=output,
                        timeout=20,
                        check=True,
                    )
                    break
    return report


async def capture_demo(destination, data, graph, wire, base, read, pages, action):
    """Record two actual game frames and the wire identified by a frozen-baseline comparison."""
    nodes = {node["id"]: node for node in graph["nodes"]}
    source, target = wire["from"], wire["to"]
    destination.mkdir(parents=True, exist_ok=True)
    for stage in ("before", "after"):
        if stage == "after":
            await action(
                "disconnect",
                node_id=source["node_id"],
                port_id=source["port_id"],
                target_id=target["port_id"],
            )
        await action("screenshot")
        shutil.copyfile(data / "rc-frame.png", destination / f"{stage}.png")
    after = await read(
        "snapshot", scope={"categories": ["hacking"], "include_neighbors": True}, budget="extended"
    )
    diff = await pages("compare_snapshots", {"before": base["snapshot_id"], "after": after["snapshot_id"]})
    (change,) = [row for row in diff if row["kind"] == "connection_removed"]
    assert change["from"] == source and change["to"] == target
    for side in ("from", "to"):
        endpoint = change[side]
        node = nodes[endpoint["node_id"]]
        port = next(p for p in node["ports"] if p["id"] == endpoint["port_id"])
        endpoint.update(node=node["type"], name=node["name"], port=port["name"], resource=port["resource"])
    result = {
        "game_version": (await read("get_status"))["game_version"],
        "baseline": "Before rebuild",
        "scope": "hacking",
        "nodes": base["node_count"],
        "ports": sum(len(n.get("ports", [])) for n in nodes.values()),
        "connections_before": base["connection_count"],
        "change": change,
    }
    (destination / "change.json").write_text(json.dumps(result, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    steam = Path.home() / ".local/share/Steam"
    parser.add_argument("--steam", type=Path, default=steam)
    parser.add_argument(
        "--runtime", type=Path, default=steam / "steamapps/common/SteamLinuxRuntime_4/_v2-entry-point"
    )
    parser.add_argument(
        "--proton", type=Path, default=Path("/usr/share/steam/compatibilitytools.d/proton-cachyos-slr/proton")
    )
    parser.add_argument(
        "--demo", type=Path, help="Record a before/after wire comparison on a graphical test display."
    )
    parser.add_argument(
        "--subscribed-item",
        metavar="ID",
        help="Require Steam's installed Workshop ZIP, match it against --zip and verify its loader path.",
    )
    parser.add_argument(
        "--measure-hacking",
        action="store_true",
        help="Measure three batches of 20 normal-budget hacking captures.",
    )
    parser.add_argument("--game", type=Path)
    parser.add_argument("--prefix", type=Path)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument(
        "--native-http", action="store_true", help="Exercise the standalone Workshop MCP endpoint."
    )
    parser.add_argument(
        "--probe", action="store_true", help="Exercise controlled actions inside the copied save."
    )
    parser.add_argument(
        "--workshop", action="store_true", help="Keep the copied profile's other enabled mods."
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        help="New temporary working directory to keep, including the private copied save.",
    )
    opts = parser.parse_args()
    if opts.evidence:
        opts.evidence.mkdir(mode=0o700, parents=False, exist_ok=False)
        asyncio.run(run(opts.evidence.resolve(), opts))
    else:
        with tempfile.TemporaryDirectory(prefix="upload-labs-rc-") as work:
            asyncio.run(run(Path(work), opts))


if __name__ == "__main__":
    main()
