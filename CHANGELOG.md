# Changelog

## Unreleased

The first public release is planned as **0.1.0** for Upload Labs 3.0.16 (build 26834449) on Steam/Proton.

- Enable the local, read-only MCP bridge in **Settings → Preferences → MCP Server**. It starts disabled and remembers the chosen port and enabled state across restarts.
- Read the live desktop, individual nodes, ports and directed connections. Select categories or player-created Node Groups, include neighboring suppliers and consumers, or page through large desktops in 16 KiB responses.
- Capture a subsystem at a verified simulation tick. The normal capture budget is 4 ms. A one-time extended budget is available for manual captures.
- Search a retained snapshot, trace resource paths and inspect boundaries, cycles, branches and disconnected components. Bounded results report coverage and continuation.
- Compare baselines after rewiring, export and reopen local snapshots, or observe a subsystem over a bounded interval. Findings include evidence for stock shortfalls, paused nodes and unused ports. Supported CPU upgrades report price, affordability and nominal clock gain.
- Run `upload-labs-mcp doctor` to check component versions, duplicate mod copies, settings, port and connection status. The server discovers Steam/Proton profiles and accepts an explicit settings path.
