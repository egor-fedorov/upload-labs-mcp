# Upload Labs MCP

[![Build and test on main](https://github.com/egor-fedorov/upload-labs-mcp/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/egor-fedorov/upload-labs-mcp/actions/workflows/release.yml)

Factory Analyzer is the read-only Upload Labs mod maintained by this project. Ask your assistant where a resource goes, whether a node stayed idle, or which wire changed after a rebuild. You make the changes in the game. The mod reads your desktop over loopback and you control its listener in Preferences.

On our test save, one capture of the hacking category returned **12 selected nodes, 41 ports and 18 directed connections** including its immediate neighbors. Subsequent queries reused that capture while the game continued running.

Version 0.2.0 is a development candidate. Its Workshop ZIP contains the in-game MCP server and standalone clients for Linux and Windows x86-64. The published 0.1.0 guide remains available for the current Workshop release. [Steam Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754) · [0.1.0 installation](https://pypi.org/project/upload-labs-mcp/0.1.0/)

[![The comparison identifies the missing wire from Build Infection to Spread Infection](docs/media/compare-rebuild.gif)](docs/media/README.md)

[Installation and troubleshooting](docs/installation.md) · [Analysis guide and API](docs/analysis.md) · [Performance](docs/performance.md) · [0.2.0 verification](docs/rc-0.2.0.md) · [Changelog](CHANGELOG.md)

## Analyze a subsystem

| Ask your assistant | What it can check |
| --- | --- |
| “Which resources enter or leave my hacking group?” | Map the resources on its ports and select a resource to identify its suppliers and consumers by node and port. |
| “Where does this hacking node get its resources?” | Capture the node and its neighborhood, trace its input wires upstream and identify the first boundary with missing evidence. |
| “What changed after I rewired the group?” | Save a named baseline, find it again after reconnecting the assistant, then compare the wiring and measurements after the edit. |
| “Was this node idle during the last minute?” | Start a bounded observation and report the sampled processing state, pause state, stock movement and any gaps. |
| “What processor upgrade can I afford?” | Read the next component price, currency and nominal clock gain for supported processors, optionally within a spending limit. |

Start with `get_status()` and `list_groups()`. For a retained baseline call `snapshot(scope={"categories":["hacking"],"include_neighbors":true})`. Pass its `data.snapshot_id` to `query_graph`, `diagnose`, or `compare_snapshots`. The [analysis guide](docs/analysis.md) includes complete call sequences and measurement definitions.

### Use a guided workflow

Both transports serve the same three Agent Skills and MCP prompts. Choose `inspect_resources(category)`, `investigate_idle(node_id)` or `compare_rebuild(category)`. The standalone client can read skills and analyze saved snapshots after the game exits. [Skill sources](src/upload_labs_mcp/skills)

## Connect your assistant

1. Install the candidate ZIP in the game's mods directory, restart Upload Labs and open **Settings → Preferences → MCP Server**.
2. Enable the server and choose **Copy MCP URL**. Add the URL as a Streamable HTTP server in your MCP client. For Codex CLI, run `codex mcp add upload_labs --url "<copied URL>"`. The unkeyed local endpoint defaults to `http://127.0.0.1:37689/mcp`.
3. Open your desktop and ask “Call get_status and list_groups. How many nodes are in hacking?” A ready desktop reports its game version and live category counts.

For a stdio client or offline analysis, choose **Prepare local client** and copy the generated client configuration. It includes the executable, arguments and paths for your profile. **Copy doctor command** checks the settings, listener and adapter. The game and client communicate on the same computer. [Platform instructions](docs/installation.md)

## Reading the desktop

Use `get_graph(categories=["hacking"])` to inspect the hacking subsystem. Call `list_groups()` to discover categories and player-created Node Groups on the current desktop.

| Tool | Result |
| --- | --- |
| `list_groups()` | `categories` lists each category ID and its live `node_count`, including zero. `node_groups` lists frame IDs and display names. |
| `get_graph(categories=["hacking", "research"])` | Nodes in either category and connections whose endpoints both belong to the selection. Isolated nodes are included. |
| `get_graph(categories=["hacking"], include_ports=True)` | Each selected node's pause state and full port details in a single game frame. Use this to inspect an entire subsystem without looking up every node separately. |
| `get_graph(group_ids=["…"], categories=["hacking"])` | Hacking nodes inside the specified frames. Pass just `group_ids` for all their members. Overlapping frames contribute each node once. |
| `get_graph(categories=["hacking"], include_neighbors=True)` | Also includes directly connected suppliers and consumers outside the selection. Their IDs appear in `external_node_ids`. |
| `get_graph()` | The full desktop. Each node has an `id`, display `name`, `type` and `category`. Each connection runs from an output (`from`) to an input (`to`). Both endpoints contain a `node_id` and a `port_id`. |
| `get_graph_page(categories=["hacking"], include_ports=True)` | One page of records and a `next_cursor`. Omit the selectors to read the entire desktop in pages, including port details if requested. |
| `get_node(node_id)` | One node's ports, resources, upstream `source`, downstream `targets`, and raw in-game `count`, `production` and `required`. An unavailable measurement is `null`. |
| `get_status()` | `offline`, `loading` or `ready`, plus game, mod and Python server versions. `supports_graph_filters` is `true` on a compatible mod, `false` on a legacy mod, and `null` while offline. An offline `reason` of `disabled` comes from saved preferences. `not_listening` means the TCP connection was refused. |

Port details include the resource, current count, production, required amount, and connected source and target IDs. Measurements use the game's raw values. A zero is a measured value and `null` means the measurement is unavailable. Port endpoints can refer to nodes outside your selection. Include `include_neighbors=True` to resolve their names and types in the same response. To check compatibility, look for `supports_graph_ports: true` in `get_status()`.

The game supplies category IDs, including those registered by other mods. Nodes without a category appear under `uncategorized`. Each query reads current frame membership. Two frames can have the same name, so pass their IDs from `list_groups()`. Each supplied selector list must contain at least one ID. A known category with zero placed nodes returns an empty graph.

Use `get_node` on a returned ID for port measurements. IDs last for the lifetime of the node in the current game session. Refresh the graph after `node_not_found`, or call `list_groups` after `group_not_found` or `unknown_category`. If a development build lacks filter support, the Python server can still read the full graph and individual nodes. Install the mod ZIP from the same build as the wheel and restart Upload Labs to enable filtering.

### Reading a large save

Use `get_graph_page` to spread the read across game frames. The game fixes the selection when the traversal starts, then samples each node's measurements and links when it visits that node. A newly placed node stays outside that selection. A node deleted before its visit is skipped. A link sampled earlier can still refer to it. Use `snapshot` for comparisons that require a verified simulation tick.

This Python MCP client loop processes each page as it arrives.

```python
args = {"categories": ["hacking"], "include_ports": True, "include_neighbors": True}
while True:
    reply = await client.call_tool("get_graph_page", args)
    if reply.is_error:
        raise RuntimeError(reply.content[0].text)
    page = reply.structured_content
    for record in page["records"]:
        print(record["kind"], record)
    if page["next_cursor"] is None:
        break
    args = {"cursor": page["next_cursor"]}
```

Each UTF-8 JSON page fits within 16 KiB, including its cursor. The bridge also budgets space for the MCP server's compact text copy. Records for a single node can span several pages. Join them by ID across the traversal.

| Record kind | Contents |
| --- | --- |
| `node` | Selected node with its ID, name, type and category. Includes `paused` when `include_ports=True`. |
| `port` | Identified by `node_id` and port `id`. Includes name, direction, resource, input `source`, and raw `count`, `production` and `required`. |
| `connection` | One directed `from` → `to` pair of node and port IDs. With `include_neighbors=True`, connections can cross the selection boundary in either direction. |
| `external_node` | Summary of a directly connected node outside the selection. Each appears once when neighbors are requested. |
| `port_target` | An outgoing target outside the selection when ports are requested and neighbors are omitted. Collect destinations from both `connection` and `port_target` by source endpoint to rebuild a port's `targets`. |

Pass only the cursor to continue. Retrying the most recently used cursor returns the same page, including the final page. A cursor expires after two idle minutes, a desktop change or a bridge restart. On `cursor_expired`, discard the partial traversal and start again. The bridge retains up to 32 recent multi-page traversals for retries. On `page_busy`, resume an existing traversal or wait for a slot to expire. If one record exceeds the page budget, the tool reports `record_too_large`. Check `supports_graph_pages` in `get_status()` for compatibility.

## Development and verification

Install Godot 4.7.2 and use `uv sync --locked` for the Python reference implementation, SDK clients and test tools. The player-facing build runs GDScript in the game and in export templates embedded in the same ZIP.

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check
uv run --locked python scripts/generate_native_contract.py --check
uv run --locked python -m unittest discover -s tests -v
```

Build the candidate from the pinned export templates and verify the resulting archive on both operating systems. [Contributing](CONTRIBUTING.md) · [Candidate build and release gates](docs/rc-0.2.0.md)
