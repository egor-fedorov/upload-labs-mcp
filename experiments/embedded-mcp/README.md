# Running Upload Labs MCP inside Godot

**Decision, 2026-12-10.** Proceed with a direct, local HTTP connection for players using a compatible client. GDScript served MCP requests inside the shipped Windows game under Proton. A Python installation can be optional for players. Preserving everything in 0.1.0 requires an additional execution mode. Once the game exits, another process must serve archives, offline help and stdio clients.

## What ran

The reference was the 0.1.0 Workshop mod and the source at `c72aa1e`. A separate QA mod loaded in a copied profile. It called the existing adapter for `get_status` and `list_groups`. Its third tool, `probe_capture`, used the production clock and capture model, retained the previous set of directed wires and wrote a schema-1 snapshot to a fixed test file. The endpoint bound a temporary loopback port and followed the bridge's enable switch. Python drove the tests and checked results against the released reader. Both MCP servers in the experiment ran in Godot.

| Environment | Observed result |
| --- | --- |
| Godot 4.7.2 synthetic desktop, official MCP client SDK 2.3.0 | Discovery using 2026-07-28 and legacy initialization using 2025-11-25 returned the same three tools. A raw HTTP client also initialized and called a tool using 2025-03-26. The probe rejected a foreign Origin. |
| Desktop lifecycle and data | Status advanced from loading to ready. Removing a wire from a two-wire fork returned exactly the Source → Right connection. Replacing the desktop invalidated the baseline. The schema-1 file preserved the exact count `9007199254740993` as a string and marked an infinite reading as non-finite. Turning the bridge off closed its HTTP port. |
| Codex CLI 0.175.0, synthetic desktop | The app server discovered the three tools over HTTP. Its own `mcpServer/tool/call` invoked `list_groups` and returned four fixture nodes. The test used an ephemeral thread and made no model turn. [Codex app server](https://developers.openai.com/codex/app-server/) |
| Upload Labs 3.0.16, Steam/Proton, Godot Mod Loader | The SDK connected directly to the running game over HTTP. The hacking category had 12 selected nodes and 18 directed wires including boundary connections. The tick advanced between successful captures and the selected node count agreed with the live category count. |
| After the game exited | The 0.1.0 archive reader opened the Godot file and exported it. A fresh native Linux Godot process then served `archive_summary` over MCP stdio for that export. Node and wire counts, tick, phase and session matched the in-game result. This exercised file interoperability and process lifetime. The standalone reader only implements this query. |

### Cost on the reference save

Twenty consecutive SDK calls used the normal 4 ms capture budget and the same hacking scope. Sixteen succeeded and four returned `capture_budget_exceeded`. The table gives nearest-rank percentiles across those 16 successes.

| Measurement | Median | p95 |
| --- | ---: | ---: |
| Copy the selected data at the game tick | 2.99 ms | 3.94 ms |
| Encode, write the test file and compare wires after that callback | 0.85 ms | 1.25 ms |
| Local SDK call, including waiting for the next tick | 48.49 ms | 56.69 ms |

These are elapsed times on one headless save. The round trip includes the other measurements. The experiment does not isolate HTTP overhead or predict rendered frame time. The test deliberately writes a file for every sample. Production can encode and analyze detached data on a bounded worker and write only when an archive is requested. Reading scene objects still belongs on the game thread. [Existing performance measurements](../../docs/performance.md) · [Godot thread-safe APIs](https://docs.godotengine.org/en/stable/tutorials/performance/thread_safe_apis.html)

## Coverage of the full product

| Responsibility in 0.1.0 | What the migration needs |
| --- | --- |
| Five live tools and post-tick capture | Reuse the current adapter, scope selection, clock, budget and pager. Two live tools and the frozen capture path ran over HTTP. Route the remaining graph, node and page operations through the same dispatcher and preserve result schemas, errors and cursor semantics. |
| `snapshot`, `query_graph`, `compare_snapshots`, `diagnose` | Share one GDScript analysis library between the game and the offline runner. The wire comparison exercises one structural change. Port and compare full results for boundary edges, cycles, unsupported measurements, compatible snapshot contexts, finding transitions and budgeted upgrade candidates. |
| `list_archives`, persistent snapshots and cursors | Keep schema-1 JSON, legacy files, names, sidecars and archive IDs readable. The proof covers one-file interchange. It does not cover directory migration, concurrent writers, symlink/reparse handling, atomic saves, quotas or Unicode search. Map the host's Linux state directory and Windows LocalAppData explicitly. A Proton game's `user://` points into its prefix. [Storage contract](../../docs/analysis.md) |
| `observe` and multiple clients | Provide private ownership and expiry for baselines, cursors and watches. The 0.1.0 stdio process gets EOF when its client exits. Finishing an HTTP request is routine between two polls of the same watch. Test explicit cancellation, abandoned clients, desktop changes, server disable and game exit. MCP 2026-07-28 removed protocol-level sessions. [Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) |
| Resources, prompts and the three skills | Package the same Markdown bytes, URIs, digests and prompt arguments. Generate a static skill manifest at build time. Keep these assets discoverable in the offline runner. Check both the skills extension and clients that use prompts. |
| Schemas, output validation and diagnostics | GDScript has no SDK in the official MCP SDK list. Use the existing typed schemas and Python results as development-time oracles. Validate structured errors, pagination and JSON values before returning results. Preserve the difference between a disabled bridge, an unavailable game, incompatible data and a missing measurement. [Official SDK list](https://modelcontextprotocol.io/docs/sdk) |
| Installation and doctor | Show the HTTP URL and status in Preferences. A disabled or closed game cannot answer even an HTTP status call. For equivalent offline diagnosis and stdio-only clients, ship a separately launchable helper for the host OS. The standalone test used an installed Linux Godot binary. Distributing clean Windows/Linux exports still requires packaging and testing. |

Two engine behaviours matter for this port. In Godot 4.7.2, parsing the bare JSON number `9007199254740993` yielded a float whose integer value was `9007199254740992`. Parsing `{"schema_version":1}` also yielded a float for that field, and `JSON.parse("[1,]")` accepted the trailing comma. Preserve exact integer strings and validate types at the wire boundary. On a pipe, reading 4,096 bytes blocked a short stdio request until more bytes or EOF arrived. The standalone probe uses bounded newline framing and the `--no-header` option. [Godot JSON](https://docs.godotengine.org/en/stable/classes/class_json.html) · [Godot stdin behaviour](https://docs.godotengine.org/en/stable/classes/class_os.html#class-os-method-read-buffer-from-stdin)

## Release gates

1. Keep the 0.1.0 stdio and `upload-labs/1` path available during migration. The existing TCP listener owns the configured port. Choose a compatible dispatch path or a separate configurable port before exposing a URL to users. Gate HTTP on the same in-game switch and verify port changes, teardown, idle readers, request limits, Origin checks, cancellation and both MCP lifecycles. The experiment's bounded HTTP reader accepts the request shape used by the tested clients. Full transport conformance remains open.
2. Compare all eleven tools, resources, prompts and skills with 0.1.0 on identical recorded inputs and labeled fixtures. Port the detached graph analysis once. Test old archives, strict numbers, ownership and quotas, concurrent reads/writes and deterministic output. Benchmark large scopes and periodic observation during rendered gameplay.
3. Package an optional host-native headless helper using that shared logic for stdio, offline archives and doctor. A local HTTP client can use the game alone. Test desktop client configurations individually. Cloud-hosted connectors have a different network boundary, including the remote connectors in Claude Desktop. [Anthropic's connector network requirements](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
4. Verify the release ZIP, host binaries and upgrade path in a clean Windows Steam installation and on Linux/Proton. Recheck legacy clients against the published companion before considering its retirement. Native Windows gameplay, native Linux gameplay and exported standalone helpers were outside this run.

## Reproduce

From the repo root, install the locked development dependencies and put Godot 4.7.2 on PATH. The optional Codex check requires a CLI with the app-server MCP methods. The real-game command uses the subscribed release ZIP, an installed Windows game under Steam and a copy of the reference profile with a populated hacking category. Use `--help` for Steam, runtime and Proton path overrides.

```sh
uv sync --locked
uv run --locked python experiments/embedded-mcp/check.py
uv run --locked python experiments/embedded-mcp/check.py --codex
uv run --locked python experiments/embedded-mcp/check.py --real-game
```

The harness removes the temporary profile and files when it exits. The experiment lives outside the release packaging inputs.
