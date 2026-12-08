# Upload Labs MCP

[![Build and test on main](https://github.com/egor-fedorov/upload-labs-mcp/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/egor-fedorov/upload-labs-mcp/actions/workflows/release.yml)

Factory Analyzer is the read-only Upload Labs mod maintained by this project. Ask your assistant where a resource goes, whether a node stayed idle, or which wire changed after a rebuild. You make the changes in the game. The mod reads your desktop over loopback and you control its listener in Preferences.

On our test save, one capture of the hacking category returned **12 selected nodes, 41 ports and 18 directed connections** including its immediate neighbors. Subsequent queries reused that capture while the game continued running.

[**Subscribe on Steam Workshop**](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754) · [**Install the MCP companion**](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/README.md#install-the-mcp-companion)

[![The comparison identifies the missing wire from Build Infection to Spread Infection](https://raw.githubusercontent.com/egor-fedorov/upload-labs-mcp/v0.1.0/docs/media/compare-rebuild.gif)](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/media/README.md)

[Installation and troubleshooting](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/installation.md) · [Analysis guide and API](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/analysis.md) · [Performance](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/performance.md) · [Candidate verification](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/rc-plan.md) · [Changelog](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/CHANGELOG.md)

## Analyze a subsystem

| Ask your assistant | What it can check |
| --- | --- |
| “Which resources enter or leave my hacking group?” | Map the resources on its ports and select a resource to identify its suppliers and consumers by node and port. |
| “Where does this hacking node get its resources?” | Capture the node and its neighborhood, trace its input wires upstream and identify the first boundary with missing evidence. |
| “What changed after I rewired the group?” | Save a named baseline, find it again after reconnecting the assistant, then compare the wiring and measurements after the edit. |
| “Was this node idle during the last minute?” | Start a bounded observation and report the sampled processing state, pause state, stock movement and any gaps. |
| “What processor upgrade can I afford?” | Read the next component price, currency and nominal clock gain for supported processors, optionally within a spending limit. |

Start with `get_status()` and `list_groups()`. For a retained baseline call `snapshot(scope={"categories":["hacking"],"include_neighbors":true})`. Pass its `data.snapshot_id` to `query_graph`, `diagnose`, or `compare_snapshots`. The [analysis guide](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/analysis.md) includes complete call sequences and measurement definitions.

### Use a guided workflow

The Python server includes three Agent Skills. A client with MCP Skills support can discover them while the game is closed. In a client with MCP prompts, choose `inspect_resources(category)`, `investigate_idle(node_id)` or `compare_rebuild(category)`. For a client that loads skills from disk, copy the matching directory with its `SKILL.md` into that client's skills directory. Connect the Upload Labs MCP server to run the tools used by the skill. [Browse the three skills](https://github.com/egor-fedorov/upload-labs-mcp/tree/v0.1.0/src/upload_labs_mcp/skills)

## Install the MCP companion

1. [Subscribe to the game mod](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754), restart Upload Labs and load your desktop. For manual installation, place the ZIP from [v0.1.0](https://github.com/egor-fedorov/upload-labs-mcp/releases/tag/v0.1.0) in the game's `mods` directory. Install one copy of the mod.
2. In **Settings → Preferences → MCP Server**, turn on **Enable MCP Server**. The bridge starts disabled on a fresh installation.
3. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) on the same computer as the game. With the game running, check your connection from PowerShell or a Linux terminal. Look for `ready`.

   ```sh
   uvx upload-labs-mcp@0.1.0 doctor
   ```

4. Register the server in your stdio MCP client. Use `uvx` as the command and `upload-labs-mcp@0.1.0` as its sole argument. See the [client configuration examples](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/installation.md#mcp-client-configuration) for Claude Desktop, Claude Code, Cursor and VS Code. For Codex, run the following command and start a new session.

   ```sh
   codex mcp add upload_labs -- uvx upload-labs-mcp@0.1.0
   ```

5. Ask **“How many hacking nodes are on my desktop?”** The assistant can call `get_status()` and `list_groups()`. Try saving a baseline, changing a wire yourself and asking what changed.

The [GitHub wheel](https://github.com/egor-fedorov/upload-labs-mcp/releases/download/v0.1.0/upload_labs_mcp-0.1.0-py3-none-any.whl) is an alternate install from the same release. The Preferences panel shows the mod version and recent bridge activity. Its copy buttons provide the diagnostic command and settings path.

Upload Labs **3.0.16** (build 26834449) is the game version tested under Steam/Proton. Windows CI exercises the installed companion against a Godot test scene. See the [installation matrix and troubleshooting guide](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/installation.md) for other configurations.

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

## Connecting to the game

The MCP client starts the Python server over stdio. The game accepts connections only on `127.0.0.1`. Turning off **Enable MCP Server** closes the game listener and its active connections immediately. The tools remain available in the MCP client, and `get_status` returns `offline`.

In **Settings → Preferences → MCP Server**, enter a port from `1` to `65535` and press **Enter** or **Apply**. You can set the port while the server is off. If a new port is busy, the game displays an error and continues listening on the current port. The game remembers both settings across restarts.

The mod stores its settings in `user://upload-labs-mcp.json`. On Windows the companion reads the game’s preferences in `%APPDATA%\Upload Labs`. Under Proton it discovers the prefix from the Steam libraries for app `3606890`. It reads preferences on each call, so clients can stay open when the port changes. If you launch the game with a separate Proton prefix, pass that same `STEAM_COMPAT_DATA_PATH` to the Python process.

Before settings are saved, the initial port is `37689` or the value of `UPLOAD_LABS_MCP_PORT` in the game's environment. The Python server also supports this variable when connecting to an older mod without a settings file. Saved game settings take precedence.

## Development

For issue forms, pull requests and instructions for adding a skill, see the [contribution guide](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/CONTRIBUTING.md).

Python 3.11 is the minimum supported version. CI tests the packaged server on Python 3.11, 3.14 and 3.15. To develop on Python 3.15, select it with `uv sync --locked --python 3.15`. Ruff and ty target 3.11 so changes stay compatible with the minimum version.

Use uv to install the project and its development tools from the committed lockfile. Run the same lint, formatting and type checks as CI from the repository root.

```bash
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check
```

Use `uv run --locked ruff format .` to apply formatting. The integration suite needs Godot 4.7 on your PATH as `godot`. It runs the mod on a disposable scene and calls the server through stdio.

```bash
uv run --locked python -m unittest discover -s tests -v
```

### Performance measurements

Run `.venv/bin/python tests/benchmark_pages.py` to reproduce the comparison. The fixture has four ports and two outgoing connections per node. The table shows p95 time spent dispatching requests and serializing replies in an active game frame, measured on a Core i5-12400F with headless Godot 4.7.2. Two readers request independent pages in the same frame. The timing excludes transport and rendering.

| Nodes | Full detailed snapshot | First page / continuation, one reader | First page / continuation, two readers |
| ---: | ---: | ---: | ---: |
| 200 | 27.07 ms | 1.54 / 1.58 ms | 3.03 / 3.42 ms |
| 1,000 | 155.96 ms | 2.07 / 1.86 ms | 3.88 / 3.45 ms |

The detailed 1,000-node snapshot used 1,017,276 bytes on the game bridge. In a separate end-to-end traversal with MCP SDK 2.3.0, the largest of 152 stdio JSON-RPC responses was 16,235 bytes including both result representations. Page counts and timings vary with the scene and machine. CI records fresh measurements and checks response sizes and graph completeness.

## Release workflow

The [candidate checklist](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/rc-plan.md) records the package, fixture and licensed-game checks. Use Conventional Commits for day-to-day changes. Add player-visible changes and upgrade notes to the `Unreleased` section of the changelog as they land. GitHub Actions builds and tests the mod ZIP and Python wheel on pull requests and pushes to `main`. The resulting artifacts are available for testing between releases.

Group related changes into a release when they give players a reason to update. Keep the version in `pyproject.toml`, `uv.lock` and the mod manifest in sync, move the accumulated notes under a dated version heading, and keep an empty `Unreleased` section for the next cycle. Pushing the matching `vX.Y.Z` tag tests both packages and attaches them to a draft GitHub Release. Review the draft before publishing it. Follow the [Workshop and GitHub release checklist](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/docs/launch.md).

Released under the [MIT License](https://github.com/egor-fedorov/upload-labs-mcp/blob/v0.1.0/LICENSE).
