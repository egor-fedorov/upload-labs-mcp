# Changelog

## Unreleased

## 0.2.0 — 2026-12-10

- Connect a Streamable HTTP client directly to the running game. Preferences copy a local MCP URL and prepare a native stdio client from the same mod ZIP.
- Use the bundled Windows or Linux x86-64 client for offline snapshots, skills, prompts and connection diagnostics. The 0.2.0 player installation is self-contained.
- Use the same eleven MCP tools and schema-1 archive format on both transports. The legacy loopback bridge remains available to 0.1.0 clients.
- Preferences show the active port after an invalid edit, a bind failure or a settings write error.
- Isolate retained history by client endpoint, read saved schema-1 baselines, and compare or diagnose frozen observations outside the game tick.

## 0.1.0 — 2026-12-08

First public release for Upload Labs 3.0.16 (build 26834449).

- Run the pinned companion with `uvx upload-labs-mcp@0.1.0`. Preferences show the mod version and recent requests and can copy the doctor command and settings path. The companion CLI accepts `--version` and global or subcommand settings paths.
- Narrow selections visit fewer group members. Manual graph queries, diagnoses and live comparisons accept `capture_budget`. Failed calls release their temporary handles. Continuing a page requires its cursor alone, plus `action="read"` for observations.
- Steam Snap discovery supports additional libraries. Flatpak and Snap discovery selects the matching settings when both the home directory and the Steam directory are symlinks. Doctor explains the verified game version and adapter state.
- Subscribe through Steam Workshop and connect a Windows or Linux MCP client using the versioned companion wheel. Windows detects Steam libraries and the game settings in AppData, and coordinates archived snapshots across clients.

- Enable the local, read-only MCP bridge in **Settings → Preferences → MCP Server**. It starts disabled and remembers the chosen port and enabled state across restarts.
- Read the live desktop, individual nodes, ports and directed connections. Select categories or player-created Node Groups, include neighboring suppliers and consumers, or page through large desktops in 16 KiB responses.
- Capture a subsystem at a verified simulation tick. The normal capture budget is 4 ms. A one-time extended budget is available for manual captures.
- Search a retained snapshot, trace resource paths and inspect boundaries, cycles, branches and disconnected components. Bounded results report coverage and continuation.
- Map incoming, internal and outgoing resource connections for a captured subsystem. Select a resource to inspect its physical endpoints and observed transfer eligibility.
- Name a baseline when saving it and search archives by name after reconnecting. Earlier unnamed archives open by their original ID.
- Discover bundled skills for resource mapping, idle investigation and rebuild comparison over MCP or install their folders from the repository. The same workflows are available as MCP prompts.
- Compare baselines after rewiring or observe a subsystem over a bounded interval. Findings include evidence for stock shortfalls, paused nodes and unused ports. Supported CPU upgrades report price, affordability and nominal clock gain.
- Run `upload-labs-mcp doctor` to check component versions, duplicate mod copies, settings, port and connection status. The server discovers Steam/Proton profiles and accepts an explicit settings path.
