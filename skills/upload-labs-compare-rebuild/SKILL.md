---
name: upload-labs-compare-rebuild
description: Capture an Upload Labs baseline before a player rebuild, find a saved baseline by name, and explain subsequent wiring and state changes.
---

Before the rebuild, capture a detailed `snapshot` for the requested subsystem with immediate neighbors. Keep its snapshot ID. When the player wants a persistent baseline, use `snapshot(action="save", snapshot_id=…, name=…)` and report its archive ID.

After a client restart, find the baseline with `list_archives(query=…)`. Several archives can share a name. Use the archive ID or capture time to identify the intended entry, then use `snapshot(action="open", archive_id=…)` to get a new process-local snapshot ID.

Once the player finishes rebuilding, call `compare_snapshots(before=…)`. This samples the original scope again at the normal frame budget. For two retained or imported snapshots, supply both IDs. A comparison requires compatible captures from the same game session and desktop generation. On a stale session, report the mismatch and offer to establish a fresh baseline.

Follow result cursors. Summarize changed connections, nodes and settings separately from numerical changes. When `visibility_limited` is true, the wire entered or left the visible selection. Check both endpoints in a wider snapshot before claiming a physical connection changed. For a finding that disappeared, check whether the input condition resolved or whether its evidence became unavailable.
