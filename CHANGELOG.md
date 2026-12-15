# Changelog

## Unreleased

## 0.3.1 — 2026-12-15

### Fixed

- All 11 MCP tools reject unknown arguments before reading the desktop. A misspelled filter now returns `bad_request` with an input hint.
- Interrupted HTTP replies and failed output jobs release newly created snapshots, cursors and observations. A duplicate request ID cannot cancel the original call by disconnecting.
- The local client ignores missing and relative profile roots during automatic discovery. Legacy snapshot directories remain read-only when the primary archive location is unavailable.
- HTTP accepts mixed-case loopback host names and repeated list headers. Empty notification replies omit the JSON content type.
- The local client identifies the unsupported method when an older game bridge requires an update.
- The local client reports an unreachable loopback port as offline on Windows. Connected bridges that stop responding still report a timeout.

### Added

- Local doctor reports identify archive write locks and include recovery guidance.
- Optional `doctor --prune-client` cleanup retains the current and previous distinct local client programs.

### Removed

- The development Python server, wheel build and PyPI workflow have been retired. The in-game endpoint and bundled stdio client share one Godot implementation.

## 0.3.0 — 2026-12-12

### Fixed

- Observations count missed slots through the end of the sampling window, including late in-flight captures. Both reports and diagnoses flag incomplete coverage.
- Live graph cursors expire on a desktop reboot even when the game reuses the same window container.
- Equivalent schema-1 scopes compare successfully when one archive omits default options.
- Deltas between exact counters and integral floating-point values preserve single-unit changes within the signed 64-bit range. Unsafe mixed differences report `precision_lost`.
- Detailed snapshots reject conflicting connection lists and port references before graph analysis or diagnosis.
- Native clients no longer receive local settings paths in MCP errors.
- Both entry points accept integral JSON ports and integer tool options written with decimal or exponent notation.
- Concurrent archive writers retry lock acquisition when the previous writer releases the lock during a contention check.
- Stdio suppresses progress and replies after an accepted cancellation.
- HTTP accepts split `Accept` headers and reports 411 when the request lacks a fixed length.

### Changed

- Comparisons flag wires that may have left the selection even when the physical connection still exists.
- Snapshot references include the time at which age and expiry were evaluated.
- Misplaced category and group filters and incompatible query selectors return `bad_request` before a live capture.
- Preferences displays selectable, scrollable setup text when the clipboard is unavailable.

### Compatibility

- Native MCP supports 2025-06-18, 2025-11-25 and 2026-07-28. The March 2025 revision with batch requests is no longer advertised.
- Discovery includes server identity.
- Missing resources return `-32602` for July 2026 and `-32002` for legacy clients. Backend failures return `-32603`.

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
