# Analyze and compare a desktop

A capture gives the assistant a stable view of a selected subsystem while the player keeps playing. Start with `get_status()` and `list_groups()`. A ready bridge with `supports_snapshots: true` can capture schema 1. The five original live tools keep their established arguments and response shapes. The analysis tools return either `data` or `error` in the structured result, with a matching JSON text representation for text clients.

## MCP tool index

| Operation | Inputs and result |
| --- | --- |
| `get_status` | Check whether a desktop is ready and which reads the adapter supports. The stdio client can also report why a game is offline. |
| `list_groups` | Discover the current categories, their node counts and the IDs of player-created Node Groups. |
| `get_graph` | Read nodes and connections on the live desktop. Filter by category or group and include ports or neighboring nodes when needed. |
| `get_graph_page` | Read a large live graph across several frames. Continue each page with its cursor. |
| `get_node` | Inspect one live node’s ports, resources, readings and connected endpoints. |
| `snapshot` | `capture` (default) takes a new scope and returns a reference. `save` exports a retained reference. `open` validates an archive and returns a new reference. `release` frees a retained ID and its graph index. |
| `query_graph` | Choose `summary`, `search`, `nodes`, `trace`, `path`, `boundary`, `components`, `topology` or `resources`. Use a retained ID or request a fresh scope. Node detail uses separate port and target records so an output can have many connections. |
| `list_archives` | List explicitly saved baselines, newest save first. Pass an optional case-insensitive name fragment via `query`. The catalog retains at most the newest 4,096 matches. Inspect `matched`, `complete` and `limits_hit`; narrow the query when it exceeds this limit. Continue with `cursor` alone. |
| `compare_snapshots` | Pass `before` with an optional `after`. Omitting `after` takes a fresh normal-budget capture of the baseline selection. Returns both IDs, contexts, counts by change type and individual changes. |
| `observe` | `start` captures the first observation and returns a watch ID. `read` returns the measurements and coverage so far. `stop` cancels outstanding work and preserves the report for the retention period. |
| `diagnose` | Pass a snapshot ID, fresh scope or watch ID. Optional `before` adds finding changes. A per-currency budget filters supported upgrade candidates. Findings include evidence, calculation, limitations and a check the player can perform. |

### Reading the Workshop tool card

Each bullet names a tool. The line below shows selected arguments, with a trailing `?` for optional ones. For example, `get_graph` accepts `{}` to read the whole desktop. To select hacking nodes and include their ports, an MCP client sends these `tools/call` parameters:

```json
{"name":"get_graph","arguments":{"categories":["hacking"],"include_ports":true}}
```

Set `include_neighbors` to `true` to include adjacent nodes as well. Both boolean options default to `false`. A trace requires `node_id` when `mode="trace"`, and a fresh comparison requires `before`. To continue a comparison page, pass its `cursor` alone. See the catalog’s `inputSchema` for every tool’s parameter names, types and defaults. [Native tool catalog](../mods-unpacked/EgorFedorov-UploadLabsMCP/native/catalog.json)

Every tool declares `additionalProperties: false` on its input object. Unknown argument names, even with a null value, return `bad_request` at stage `input` before any live read. For example, use `snapshot(scope={"group_ids":["123"]})` for a frame, `diagnose(scope={"node_ids":["123"]})` for a machine and `query_graph(capture_budget="extended")` for a larger manual capture. The currency keys inside `diagnose.budget` remain dynamic.

## Capture and explore

**Scope.** The default is the detailed desktop. Each supplied list of categories or group IDs selects a union, and supplying both takes their intersection. The optional `node_ids` anchor list and `radius` select a physical neighborhood and intersect it with those filters. A group can have an empty selection. IDs must come from this running desktop. External suppliers and consumers are compact summaries when `include_neighbors` is true. Detailed selected ports still record the identities of physical endpoints outside the selection. `detail="compact"` omits port measurements. Unknown types can provide a summary with an explicit unsupported state. Use `query_graph(mode="nodes", node_ids=[...])` for several nodes or `trace`/`path` with a start ID to automatically capture a local neighborhood.

**Coverage.** A trace follows upstream by default. Choose downstream to explore consumers. Search matches ID, name or type, with exact category, type and resource filters. Use `category` only in `mode="search"`. To limit the capture, use `scope={"categories":["hacking"]}` or `scope.group_ids`. Live graph tools accept `categories` and `group_ids` directly. Components describe the selected induced graph. A resource-specific trace stops at an unverified route between ports within a node. Read its frontier records before interpreting an unsuccessful path search. Traversals default to depth 3, 50 nodes and 256 examined edges. Their maxima are 12, 500 and 2,000. `complete: false` and `limits_hit` describe incomplete search or observation coverage. `next_cursor` continues the display of an already computed result. Continue with the same tool and cursor alone (also supply `action="read"` for observations). A page can be retried. Missing coverage and more pages can occur together.

**Capture cost.** The mod targets a 4 ms game-thread copy by default. A one-time manual `snapshot(budget="extended", ...)` raises the cooperative budget to 250 ms and can visibly stall a frame. `query_graph`, `diagnose`, and `compare_snapshots` accept an explicit `capture_budget="extended"` for a fresh read. Pass it only when the tool will capture a new state. The separate `diagnose.budget` option limits in-game spending. Watch sampling always uses the normal budget and reports missed samples. On `capture_budget_exceeded`, reduce the scope, use compact data, or request the larger manual capture if the player accepts the cost. The legacy `get_graph_page` can visit a large desktop incrementally across frames. Use a strict capture when comparing simulation states. [Measurements and limitations](performance.md)

**Diagnostic coverage.** For a snapshot, `diagnose` reports how many selected nodes had detailed ports. External summaries are excluded from these counts. `verified_process_inputs` counts ports that the stock recipe identified as portion requirements. `eligible_process_inputs` counts those observed after a tick on an explicitly unpaused machine. `testable_process_inputs` counts eligible ports with a nonnegative amount and a positive requirement expressed in the same known unit. The remaining eligible ports count as `unsupported_process_inputs`. Physical inputs with other or unknown roles count as `unverified_input_ports`. When detail, state, comparable measurements or applicable mechanics are missing, `complete` is false and `limits_hit` lists each reason once. An empty findings list means the tested rules found nothing in that selection. Comparing a shortfall requires the same unit across snapshots. A lost unit, changed unit or untestable requirement yields `no_longer_observable`.

Continue an analytics page with its nonempty cursor alone. For observation pages also supply `action="read"`. Sending a cursor with filters, limits or a capture budget returns `bad_request` even if those arguments match their default values. An expired cursor or one owned by another tool returns `cursor_expired`.

## Worked examples

The examples use a connected Python MCP client. The helper also works with clients that expose only text content.

```python
import json

async def read(tool, **args):
    reply = await client.call_tool(tool, args)
    body = reply.structured_content or json.loads(reply.content[0].text)
    if reply.is_error:
        raise RuntimeError(body)
    return body.get("data", body)

async def records(name, **args):
    page = await read(name, **args)
    while True:
        for record in page["records"]:
            yield record
        if not page["next_cursor"]:
            break
        args = {"cursor": page["next_cursor"]}
        if name == "observe":
            args["action"] = "read"
        page = await read(name, **args)
```

**Compare two archived states offline.** Open each archive inside the same running companion. Use their returned snapshot handles for the comparison. The archives must describe the same game session, desktop generation, scope and detail, with the older capture first.

```python
older = await read("snapshot", action="open", archive_id=older_archive_id)
newer = await read("snapshot", action="open", archive_id=newer_archive_id)
async for change in records("compare_snapshots", before=older["snapshot_id"], after=newer["snapshot_id"]):
    print(change["kind"], change)
```

**What changed after I rebuilt hacking?** Capture at the beginning of the conversation. After the player edits, compare against that ID. A new measurement value and a removed wire have different record types. For a manual comparison of a large group, `compare_snapshots(before=id, capture_budget="extended")` captures the original scope once at the higher budget.

```python
scope = {"categories": ["hacking"], "include_neighbors": True}
base = await read("snapshot", scope=scope)
summary = await read("query_graph", mode="summary", snapshot_id=base["snapshot_id"])
print(summary["selected_nodes"], summary["observed_ports"], summary["connections"])
# After the player completes the edit
delta = await read("compare_snapshots", before=base["snapshot_id"])
print(delta["counts"])
async for row in records("compare_snapshots", before=base["snapshot_id"], after=delta["after_id"]):
    if row["kind"] in {"connection_removed", "finding_changed"}:
        print(row)
```

The reference save returned 12 selected nodes, 41 observed ports and 18 connections. In the isolated QA profile a controlled disconnection produced a removed-link record; the earlier snapshot continued to describe the original group.

**Can I find my baseline after reconnecting?** Save it before the edit. After reconnecting to the same archive directory, search by name, choose the entry by its ID or timestamp, and open it. This example follows the ID returned by the save.

```python
saved = await read("snapshot", action="save", snapshot_id=base["snapshot_id"], name="Before rebuild")
# In the new client session
matches = [row async for row in records("list_archives", query="rebuild")]
baseline = next(row for row in matches if row["archive_id"] == saved["archive_id"])
restored = await read("snapshot", action="open", archive_id=baseline["archive_id"])
delta = await read("compare_snapshots", before=restored["snapshot_id"])
print(delta["counts"])
```

**Which resources cross the boundary?** Use the same detailed category snapshot for both queries. The first call counts selected ports per resource, including disconnected ports. It also counts incoming, internal and outgoing wires. Pass a resource from the first result to see its physical endpoints.

```python
totals = await read("query_graph", mode="resources", snapshot_id=base["snapshot_id"])
print(totals["records"], totals["complete"], totals["limits_hit"])
for total in totals["records"]:
    if total["incoming_connections"]:
        async for row in records("query_graph", mode="resources", resource=total["resource"],
                                 snapshot_id=base["snapshot_id"]):
            if row["kind"] == "connection" and row["direction"] == "incoming":
                print(row["from"], row["to"], row["resource_basis"], row["transfer_eligible"])
        break
```

For a wire with two detailed endpoints, connections, output targets and the input supplier must agree. A contradiction returns `invalid_result` on capture or `archive_invalid` on import. External summaries and compact nodes can lack port details. A change with `visibility_limited=true` only establishes that the wire entered or left the selection. Check a wider capture before concluding the player rewired it.

Mixed integer and float deltas use exact subtraction when the float represents an integer in the signed 64-bit range. If a large exact counter would lose precision, the delta reports `precision_lost`. Missing scope defaults on a schema-1 archive have the same meaning as explicit defaults.

A bidirectional port contributes to both direction counts. A connection can take its resource label from either captured endpoint, including when a neighboring node is outside the scope. Conflicting labels leave the wire unclassified. Read `complete`, `limits_hit` and `unclassified_connections` before interpreting a zero. The optional eligibility flag describes the source's active target selection. Physical connectivity alone cannot establish throughput.

**Where does a node get its resources?** Use the group snapshot to find a selected node, inspect its ports in bulk, then trace one observed resource. Omitting `snapshot_id` on a trace takes a fresh local capture. Specify the same ID when all answers must refer to the baseline.

```python
matches = await read("query_graph", mode="search", snapshot_id=base["snapshot_id"], category="hacking")
node = matches["records"][0]["id"]
ports = [row async for row in records("query_graph", mode="nodes", node_ids=[node],
                                      snapshot_id=base["snapshot_id"]) if row["kind"] == "port"]
for port in ports:
    if port.get("source") and port.get("resource"):
        route = await read("query_graph", mode="trace", node_id=node, resource=port["resource"],
                           direction="upstream", max_depth=3, snapshot_id=base["snapshot_id"])
        print(port["resource"], route["records"], route["limits_hit"])
        break
```

**Was this process idle?** Request a minute of samples. Read the report later in the same MCP session, or stop early. Inspect `observed_from`, `observed_until`, `samples`, `missed` and the stop reason. For each recognized process the report counts sampled running, idle and paused states. A sampled stock trend counts increases/decreases only across adjacent qualifying observations. An example finding on the test save was a verified Process input with 0 available and a required portion of 1. The game's own gate was closed at the check. Sampling starts immediately and includes slots strictly before the deadline, up to the sample cap. A delayed final read counts as a gap. Report idle counts among successful samples, with gaps and observed times. A sample count cannot establish the fraction of wall time spent idle.

```python
watch = await read("observe", action="start", scope={"node_ids": [node], "radius": 1},
                   interval_seconds=2, duration_seconds=60, max_samples=30, memory_mib=8)
# Later, in this MCP process
report = await read("diagnose", watch_id=watch["watch_id"])
print(report["observed_from"], report["observed_until"], report["samples"], report["missed"])
async for row in records("diagnose", watch_id=watch["watch_id"]):
    print(row)
```

A snapshot of an eligible stock processor can also be inspected with `diagnose(snapshot_id=id, budget={"money": 50000})`. The real-game upgrade test returned cost 46,080 and base clock 512 → 1,024 Hz. A candidate describes an affordable next level for that processor at capture time. Sustained throughput, profit and payback require additional evidence. [Game mechanics, diagnostic rules and research boundaries](game-adapter.md)

## Identity, history and retention

| Item | Scope and lifetime |
| --- | --- |
| Node, port, group | A node/group ID identifies the live game object in its session and desktop generation. A port ID is local to its node. Deletion or re-creation requires a new lookup. A bridge restart or rebind creates a new session. Desktop replacement and reboot change the generation. |
| Snapshot | A random process-local ID references an immutable document. Its source is `live_capture` at acquisition, `retained` on reuse, or `imported` for an archive. UTC capture time, age, game monotonic time, tick, phase, schema and expiry travel with the reference. Reusing an ID can never refresh its data. |
| In-memory store | Each client workspace may retain 32 handles of each kind. The server process allows 64 of each kind across all workspaces. Snapshot handles expire after 15 minutes. Free a baseline with `snapshot(action="release", snapshot_id=id)`. Graph indexes are retained with their parent when the memory quota permits. All workspaces draw from the same 64 MiB allowance for snapshots, watches and cursor results. Shared data is charged conservatively. Temporary decoding and computation also use memory. |
| Result cursor | Each multi-page result remains addressable for two minutes from its first page, scoped to the originating tool and client workspace. A computed page can outlive a released snapshot. Its `age_seconds` and `expires_in_seconds` refer to the UTC `evaluated_at` instant. Reading another page does not renew or guarantee access to the snapshot ID. Live `get_graph_page` traversals expire on a desktop change or reboot, even when the game reuses the same windows. Whole analysis responses target 16 KiB including the structured and compact text copies. The game capture is limited to 8 MiB, and raw bridge requests to 4,096 bytes. MCP request bodies allow 64 KiB. |
| Observation | Up to four active watches per server process, including pending starts. Defaults are 2 s between samples, 60 s duration, up to 600 slots and 16 MiB per watch. Intervals range from 0.25 to 600 s; duration, sample slots and per-watch memory are capped at 600 s, 600 and 64 MiB respectively. Completion, cancellation, memory limits or context changes end sampling. A finished report lasts 15 minutes. EOF ends all work for that client. Each stdio process has its own quotas and IDs. On HTTP, URLs copied separately from Preferences give clients separate handle and cursor namespaces. Requests using the plain /mcp URL share a workspace. Watches on a stateless HTTP endpoint stop at their configured bounds or on explicit stop, game restart or listener shutdown. |
| Archive | `snapshot(action="save", snapshot_id=id)` writes schema-1 JSON under the game profile’s `upload-labs-mcp/archives-v2` directory. The generated stdio configuration passes this same directory through `--archives`. Each archive has a random ID and optional name in a sibling `.meta` file. Native writers share a lock and a 128 MiB directory limit. Open a saved ID on either transport. Remove its JSON and metadata files to delete the archive. The native reader also recognizes the historical `$XDG_STATE_HOME/upload-labs-mcp/snapshots` (default `~/.local/state/upload-labs-mcp/snapshots`) or `%LOCALAPPDATA%\Upload Labs MCP\snapshots` directory. Earlier standalone JSON files can be opened by ID. |

A diff requires the same schema, game version, session, desktop, capture phase, scope and detail, with a nondecreasing tick and monotonic time. Scope changes can add or remove a node from the result. A new ID after a reboot cannot establish that two objects represent the same machine. Finding changes distinguish `resolved` from `no_longer_observable` when a relevant port, node or measurement disappears.

## Protocol and implementation

The in-game `mod_main.gd` attaches the Preferences panel from `ui/` and owns the loopback listener. The panel validates edits and displays the effective port returned by the listener. A POST to `/mcp` goes through `native/http.gd` and the shared `native/rpc.gd` dispatcher. A newline-delimited `upload-labs/1` request uses the existing raw bridge. Both readers enqueue snapshot requests in `game/capture_queue.gd`. Matching scopes, budgets and desktops share one frozen result at the verified tick. Each caller can cancel independently. The following process update delivers the result to MCP or schedules encoding for raw TCP clients. The clock, capture model, graph reader and live pager are in `game/`. An HTTP response closes its connection after one JSON object. The server validates loopback Host and Origin, bounds the request body and sends partial writes.

The native server advertises MCP 2025-06-18, 2025-11-25 and 2026-07-28. A legacy initialize offering 2025-03-26 receives 2025-11-25 as the alternative. Each frame carries one request. The March batch revision is no longer advertised. Modern discovery includes server information in `_meta`. A missing resource returns `-32602` for July 2026 or `-32002` for legacy clients. Backend failures return `-32603` and preserve the underlying code in `error.data`.

HTTP accepts one loopback HTTP/1.1 POST per connection, with JSON and a fixed `Content-Length` up to 65,536 bytes. Host names in `Host` and the optional `Origin` are case-insensitive. Both must identify the same allowed loopback host and port over HTTP. Repeated `Accept`, `Via` and `Cache-Control` fields are combined. Unused `X-*` repetitions are ignored. Duplicate routing, framing and MCP headers are rejected. An accepted notification receives an empty 202 without a content type. Missing length, including a chunked-only upload, returns HTTP 411. Conflicting framing returns 400. After accepting stdio cancellation, the server drops pending handles and sends no further progress or result for that ID. A committed archive survives cancellation.

Each HTTP request ID stays reserved in its workspace until the last byte of the reply has been accepted by the socket or the connection closes. On cancellation, timeout, output failure or an observed disconnect before that point, the server discards new handles and stops any watch started by that request. It keeps older handles and permits retries of previously issued cursors. The socket cannot confirm that the assistant processed a reply. Successfully written handles follow their ordinary expiry rules.

In standalone mode the same dispatcher runs in `native/stdio.gd`. The client reads the active game via the raw bridge and can open archived documents on disk. `native/service.gd` manages tool calls, observations, cancellation and retention. Detached snapshots feed `graph_index.gd` and the analysis modules for querying, comparison and findings. File I/O, indexing, numeric comparisons, output checks and encoding run outside the post-tick callback. The [contract sources](../contracts/) and [skills](../skills/) compile into the native catalog and standalone snapshot schema via `scripts/generate_native_contract.py`. [Godot thread-safe APIs](https://docs.godotengine.org/en/stable/tutorials/performance/thread_safe_apis.html)

Use `tools/list` for input and output schemas. Analysis tool failures set `isError` and return `error.code`, `stage`, `retryable` and `hint`. Malformed tool arguments can also produce SDK validation errors. The MCP resources `upload-labs://help/measurements` and `upload-labs://catalog/{resource_id}` provide measurement help and a single live catalog entry. The prompts `compare_rebuild`, `inspect_resources` and `investigate_idle` serve workflows from the bundled skill catalog. Supporting clients discover `io.modelcontextprotocol/skills`, call `skills/list` or `skills/get`, then fetch the chosen Markdown file with `resources/read`. For example, `skill://upload-labs-trace-resources/SKILL.md` is available offline. Each manifest gives the SHA-256 digest and byte length of its file. [MCP tools and structured results](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

| Condition | Example code / next action |
| --- | --- |
| Game, settings or compatibility | `not_listening`, `disabled`, `invalid_config`, `scene_loading`, `upgrade_required`, `adapter_incompatible`. Run the doctor and inspect the reported configuration. |
| Simulation state or object | `consistency_unavailable`, `stale_session`, `node_not_found`. Resume the simulation or rediscover the current desktop. |
| Retention or selection | `capture_budget_exceeded`, `snapshot_too_large`, `capacity_exceeded`, `record_too_large`, `snapshot_expired`, `cursor_expired`. Narrow the capture, release an unused handle or restart the traversal. |
| Missing measurement | Read the port's `metrics` entry. Zero is observed. States distinguish unavailable, unsupported, non-finite and exact large integer values. A compact or external node can omit the entire port list. |
