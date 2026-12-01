# Changelog

## Unreleased

<!-- Collect player-visible changes here until the next release. -->

## 0.5.0 — 2026-11-30

- Read large desktops, categories and Node Groups with `get_graph_page`. Pages carry node, port and directed link records within a 16 KiB JSON budget, including for nodes with thousands of targets.
- Continue with `next_cursor` alone until it is `null`. Selection membership is fixed at the start and each node's values are sampled once on its visit. Retrying the last cursor returns the same records.
- Added packaged integration checks and a reproducible benchmark covering 1,000 nodes, 2,000 connections, two readers and the byte size of MCP stdio responses.
- Update the mod ZIP and the Python package, restart Upload Labs and reconnect the MCP client. Check `supports_graph_pages` in `get_status()`. Existing `get_graph` calls still produce a single-frame snapshot.

## 0.4.0 — 2026-11-30

- Pass `include_ports=True` with categories or Node Group IDs to read all selected nodes' port measurements, resources, connections and pause states in one game snapshot. Immediate external neighbors retain their compact summaries.
- Update both packages and restart the game and the MCP client for detailed group queries. Check `supports_graph_ports` in `get_status()`. With an older mod, use `get_node` for individual nodes.

## 0.3.0 — 2026-11-30

- The mod ID is now `EgorFedorov-UploadLabsMCP`. When upgrading a manual installation, remove `Egorf-UploadLabsMCP.zip` from the game’s `mods` directory before installing `EgorFedorov-UploadLabsMCP.zip`. Your saved MCP settings carry over.
- Request individual categories such as `hacking` or inspect named Node Groups by ID. Use `list_groups` to discover category counts and frame IDs. Add `include_neighbors=True` to see the immediate suppliers and consumers outside a selection.
- `get_status` reports component versions, filter support and the reason the game bridge is offline.
- Install the 0.3.0 mod ZIP and Python wheel, restart the game and reconnect the MCP client. Existing preferences carry over. The 0.3.0 Python server can read a full graph from a 0.2.0 mod and gives an upgrade hint on filtered queries.
- Release checks exercise the ZIP and wheel together. A matching version tag prepares a draft GitHub Release with both artifacts.

## 0.2.0 — 2026-11-30

The game bridge now starts **disabled by default**. To upgrade from 0.1.0, update both the mod and the Python package, restart Upload Labs, then turn on **Enable MCP Server** under **Settings → Preferences → MCP Server**.

- Players can toggle the bridge and change its port while the game is running. Both settings persist across restarts.
- Turning the bridge off closes active connections immediately. If a requested port is busy, the bridge keeps listening on its current port.
- On Linux with Steam/Proton, the Python server discovers the saved port on each tool call. An open Codex session picks up port changes automatically.

## 0.1.0 — 2026-11-30

- Added a Godot mod and a local Python MCP server for inspecting the live Upload Labs desktop over stdio.
- Added three read-only tools. `get_status` reports game availability, `get_graph` lists nodes and directed port connections, and `get_node` returns a node’s resources, neighbors, and port measurements.
- The game bridge listens on `127.0.0.1:37689` by default. Players can select another port with `UPLOAD_LABS_MCP_PORT`.
