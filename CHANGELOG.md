# Changelog

## 0.2.0 — 2026-11-30

The game bridge now starts **disabled by default**. To upgrade from 0.1.0, update both the mod and the Python package, restart Upload Labs, then turn on **Enable MCP Server** under **Settings → Preferences → MCP Server**.

- Players can toggle the bridge and change its port while the game is running. Both settings persist across restarts.
- Turning the bridge off closes active connections immediately. If a requested port is busy, the bridge keeps listening on its current port.
- On Linux with Steam/Proton, the Python server discovers the saved port on each tool call. An open Codex session picks up port changes automatically.

## 0.1.0 — 2026-11-30

- Added a Godot mod and a local Python MCP server for inspecting the live Upload Labs desktop over stdio.
- Added three read-only tools. `get_status` reports game availability, `get_graph` lists nodes and directed port connections, and `get_node` returns a node’s resources, neighbors, and port measurements.
- The game bridge listens on `127.0.0.1:37689` by default. Players can select another port with `UPLOAD_LABS_MCP_PORT`.
