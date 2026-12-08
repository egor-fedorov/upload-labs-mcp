"""Read-only installation diagnostics for the local Upload Labs bridge."""

from __future__ import annotations

import asyncio
import io
import json
import sys
from importlib.metadata import version
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .settings import APP_ID, BridgeError, Connection, Installation, resolve_connection

_MOD_IDS = ("EgorFedorov-UploadLabsMCP", "Egorf-UploadLabsMCP")
_FIXES = {
    "disabled": "Turn on Enable MCP Server in Settings > Preferences.",
    "not_listening": "Start Upload Labs, open Preferences and check the listening port.",
    "timeout": "Wait for the game to finish loading, then retry doctor.",
    "loading": "Load a desktop and run doctor again.",
    "protocol_mismatch": "Check the selected port and install the matching game mod.",
    "adapter_incompatible": "Check the game build and update the game adapter.",
    "consistency_unavailable": "Resume the desktop and retry. If it persists, check the game build and mods that alter simulation timing.",
    "version_mismatch": "Install the ZIP and wheel from the same build, restart the game and reconnect the MCP client.",
}


def _mod_manifest(source: str, path: Path, raw: bytes) -> dict | None:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("manifest must be an object")
    mod_id = f"{data.get('namespace')}-{data.get('name')}"
    if mod_id not in _MOD_IDS:
        return None
    return {"source": source, "path": str(path), "id": mod_id, "version": data.get("version_number")}


def _installed_mods(install: Installation, issues: list[str]) -> list[dict]:
    found = []
    directories = [
        ("manual", install.directory / "mods", "*.zip"),
        ("workshop", install.steamapps / "workshop/content" / APP_ID, "*/*.zip"),
    ]
    for source, folder, pattern in directories:
        for path in sorted(folder.glob(pattern)):
            try:
                if not path.is_file():
                    continue
                with ZipFile(path) as archive:
                    for mod_id in _MOD_IDS:
                        entry = f"mods-unpacked/{mod_id}/manifest.json"
                        if entry not in archive.namelist():
                            continue
                        if archive.getinfo(entry).file_size > 65536:
                            raise ValueError("manifest exceeds 64 KiB")
                        mod = _mod_manifest(source, path, archive.read(entry))
                        if mod:
                            found.append(mod)
            except (OSError, ValueError, BadZipFile, RuntimeError) as exc:
                issues.append(f"Cannot inspect {path}: {exc}")
    for mod_id in _MOD_IDS:
        path = install.directory / "mods-unpacked" / mod_id / "manifest.json"
        try:
            if not path.is_file():
                continue
            with path.open("rb") as source_file:
                raw = source_file.read(65537)
            if len(raw) > 65536:
                raise ValueError("manifest exceeds 64 KiB")
            mod = _mod_manifest("unpacked", path, raw)
            if mod:
                found.append(mod)
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as exc:
            issues.append(f"Cannot inspect {path}: {exc}")
    return found


def _describe_install(install: Installation, issues: list[str]) -> dict:
    mods = _installed_mods(install, issues) if install.usable else []
    if len(mods) > 1:
        issues.append(
            f"Multiple copies of Upload Labs MCP detected for {install.directory}. Select a single copy."
        )
    if any(mod["id"] == _MOD_IDS[1] for mod in mods):
        issues.append("Old Egorf namespace detected. Back up the old ZIP outside mods before upgrading.")
    return {
        "library": str(install.steamapps.parent),
        "game_directory": str(install.directory),
        "runtime": install.runtime,
        "build": install.build,
        "executable_found": install.usable,
        "settings_file": str(install.settings) if install.settings else None,
        "mods": mods,
    }


async def diagnose(settings: Path | None = None) -> dict:
    from .transport import request_at

    conn = resolve_connection(settings=settings, inventory=True)
    report = _report(conn)
    if conn.error:
        return {**report, "stage": "settings", "code": conn.error.code, "action": str(conn.error)}
    if conn.enabled is False:
        return {**report, "stage": "settings", "code": "disabled", "action": _FIXES["disabled"]}
    assert conn.port is not None  # The resolver sets a port on every successful result.
    try:
        # The same single loopback handshake used by get_status; no background scans.
        async with asyncio.timeout(4):
            status = await request_at(conn.port, "get_status")
    except (TimeoutError, BridgeError) as exc:
        code = "timeout" if isinstance(exc, TimeoutError) else getattr(exc, "code", "bridge_error")
        return {
            **report,
            "stage": getattr(exc, "stage", "connect"),
            "code": code,
            "detail": str(exc),
            "action": _FIXES.get(code, "Check the endpoint and matching mod, then retry."),
        }
    report["game"] = status
    if not isinstance(status, dict) or status.get("status") not in {"ready", "loading"}:
        code = "protocol_mismatch"
    elif status.get("adapter_state") in {"adapter_incompatible", "consistency_unavailable"}:
        code = status["adapter_state"]
    elif status.get("mod_version") != report["server_version"]:
        code = "version_mismatch"
    elif status.get("adapter_state") == "scene_loading":
        code = "loading"
    else:
        code = status["status"]
    action = _FIXES.get(code, "The desktop is ready. Read it with your MCP client.")
    if code in {"adapter_incompatible", "consistency_unavailable"}:
        expected = status.get("expected_game_version")
        actual = status.get("game_version")
        if expected and actual and expected != actual:
            action = f"Capture adapter expects {expected}. Running game: {actual}. {action}"
        elif message := status.get("adapter_message"):
            action = f"{message} {action}"
        if status["status"] == "ready" and status.get("supports_graph_filters"):
            action += " Use list_groups, get_graph or get_node for live reads while the desktop is available."
    return {
        **report,
        "stage": "bridge",
        "code": code,
        "action": action,
    }


def _report(conn: Connection) -> dict:
    issues = list(conn.issues)
    installs = [_describe_install(install, issues) for install in conn.installs]
    return {
        "server_version": version("upload-labs-mcp"),
        "sdk_version": version("mcp"),
        "installations": installs,
        "settings_file": str(conn.settings) if conn.settings else None,
        "settings_source": conn.settings_source,
        "enabled": conn.enabled,
        "host": "127.0.0.1",
        "port": conn.port,
        "port_source": conn.port_source,
        "issues": issues,
    }


def run(settings: Path | None, as_json: bool) -> int:
    report = asyncio.run(diagnose(settings))
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        if isinstance(sys.stdout, io.TextIOWrapper):
            sys.stdout.reconfigure(errors="backslashreplace")
        print(f"Upload Labs MCP {report['server_version']} (SDK {report['sdk_version']})")
        for install in report["installations"]:
            print(f"Game: {install['runtime']} build {install['build']} at {install['game_directory']}")
            for mod in install["mods"]:
                print(f"  {mod['source']}: {mod['id']} {mod['version']} at {mod['path']}")
            if not install["mods"] and install["executable_found"]:
                print("  No Upload Labs MCP mod found in the default mod directories.")
        print(f"Settings ({report['settings_source']}): {report['settings_file'] or 'none found'}")
        print(f"Endpoint ({report['port_source'] or 'unresolved'}): {report['host']}:{report['port'] or '?'}")
        for issue in report["issues"]:
            print(f"Note: {issue}")
        if game := report.get("game"):
            print(f"Game version: {game.get('game_version')}  Running mod: {game.get('mod_version')}")
        print(f"{report['stage']}: {report['code']}. {report['action']}")
    return 0 if report["code"] == "ready" else 1
