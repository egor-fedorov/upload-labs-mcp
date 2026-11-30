# Upload Labs MCP

Ask Codex “Where does this downloader get its input, and how much is there right now?” The mod reads the live desktop in Upload Labs. A local MCP server exposes its nodes, connections, and port measurements to the assistant.

## Installation

The target is Upload Labs 3.0.16 on Steam under Linux/Proton (build 26834449, Godot Mod Loader 7.0.1). Install Python 3.11+ and a stdio-capable MCP client on the same computer as the game. Run these commands from the repository root.

1. Build the mod ZIP.

   ```bash
   python3 scripts/build_mod.py
   ```

2. In Steam, open **Upload Labs → Manage → Browse local files**. Create a `mods` directory next to `Upload Labs.exe` and copy `dist/Egorf-UploadLabsMCP.zip` into it as a ZIP. Start or restart the game.

3. Install the Python server in a virtual environment. With `uv`, run

   ```bash
   uv venv --python '>=3.11'
   uv pip install .
   ```

4. Register the server with Codex, then open a new session.

   ```bash
   codex mcp add upload_labs -- "$PWD/.venv/bin/upload-labs-mcp"
   ```

   For another stdio MCP client, set its server command to the absolute path of the same executable. The client starts the Python process. [Codex MCP configuration](https://developers.openai.com/codex/mcp/)

## Reading the desktop

| Tool | Result |
| --- | --- |
| `get_status()` | `offline` when no mod is listening, `loading` while the desktop is unavailable, or `ready`. Includes the game version when the mod responds. |
| `get_graph()` | All nodes on the desktop, including isolated ones. Each node has a string `id`, a display `name`, and a `type`. Each connection runs from an output (`from`) to an input (`to`). Both endpoints contain a `node_id` and a `port_id`. |
| `get_node(node_id)` | One node's ports, their resources, upstream `source`, downstream `targets`, and raw in-game `count`, `production`, and `required` values. An unavailable measurement is `null`. |

Start with `get_graph` and pass the ID of a node to `get_node`. Multiple nodes can share a display name. An ID lasts for the lifetime of the node in the current game session. If a call returns `node_not_found`, refresh the graph. Each call reads the current state, so amounts can change between calls.

## Connecting to the game

The Python server speaks MCP over stdio and contacts the mod over TCP at `127.0.0.1:37689`. Start the game and client in either order. If `get_status` reports `offline` while the game is open, check that the ZIP is in `mods` and look for `UploadLabsMCP: listening` in the Godot log.

If the port is in use, set `UPLOAD_LABS_MCP_PORT` for both processes. For example, enter `UPLOAD_LABS_MCP_PORT=37690 %command%` in the Steam launch options, then configure Codex with the matching port.

```bash
codex mcp add upload_labs --env UPLOAD_LABS_MCP_PORT=37690 -- "$PWD/.venv/bin/upload-labs-mcp"
```

## Development

Install the Python package with `uv pip install -e .` to test changes from the working tree. The integration test also needs Godot 4.7 available as `godot` on your PATH. It runs the mod on a disposable scene and calls the server through stdio. It covers branching connections, a deleted node, missing and zero measurements, and reconnecting after the game restarts.

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Released under the [MIT License](LICENSE).
