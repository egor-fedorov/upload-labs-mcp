# Changelog

## Unreleased

## 0.2.0 — 2026-12-10

### Added

- The mod serves MCP over local Streamable HTTP directly from Godot. Each client with its own workspace URL has separate snapshots, cursors and observations.
- The Workshop ZIP includes a native stdio client for Windows and Linux x86-64. It supports offline archive analysis, MCP prompts and skills, and connection diagnostics.

### Changed

- Python is now optional for players. The in-game preferences provide the HTTP endpoint and the configuration for the bundled stdio client.
- Concurrent snapshot requests for the same desktop, scope and capture budget share one post-tick capture. Graph analysis runs on the captured data outside the simulation tick.

### Fixed

- The preferences panel now reports the active port after invalid input, a failed bind or a settings write error.

### Compatibility

- Both native transports support the eleven tools introduced in 0.1.0. The legacy bridge still accepts the 0.1.0 Python companion, and the bundled client can reopen schema-1 archives.

## 0.1.0 — 2026-12-08

First public release for Upload Labs 3.0.16 (build 26834449).

### Added

- A read-only Godot bridge exposed the factory through a Python stdio companion. The bridge was disabled by default and persisted its enabled state and port across restarts.
- Live graph queries returned nodes, ports, resource readings and connections. Queries supported category and player-group filters, external neighbors and pagination for large desktops.
- Post-tick snapshots had a default 4 ms capture budget and an extended budget for manual requests. Named archives, before-and-after comparisons and bounded observations supported analysis over time.
- Graph analysis traced suppliers, consumers and resource paths, and identified group boundaries, branches, cycles and disconnected components.
- Diagnostics reported paused machines, unused ports and verified input shortfalls. For supported CPU upgrades, findings included the price and nominal clock gain.
- Three bundled skills and matching MCP prompts covered resource tracing, idle investigation and rebuild comparison.
- The companion discovered Steam settings on Windows and under Proton, including additional libraries and Flatpak or Snap paths. Its doctor command reported component versions, the selected settings, duplicate mod installs and connection failures.
