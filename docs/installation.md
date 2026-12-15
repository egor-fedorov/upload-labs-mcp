# Installation and connection diagnostics

## Install the mod

The ZIP contains the in-game server and optional local clients for x86-64 Windows and Linux. Use a separate AI assistant that supports MCP. The server listens locally. Check what your client sends to its model provider.

1. Subscribe in Steam Workshop for automatic updates. For a manual install, place the intact ZIP in the `mods` directory next to Upload Labs. Steam’s **Manage → Browse local files** opens the correct installation. Keep one copy of the mod active. [Steam Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3852842754) · [Download the latest released ZIP](https://github.com/egor-fedorov/upload-labs-mcp/releases/latest/download/EgorFedorov-UploadLabsMCP.zip)
2. Restart Upload Labs, open a desktop and enable **Settings → Preferences → MCP Server**. The initial port is `37689`. Enter a port from 1 to 65535 and use **Apply** or **Enter** to save a change.
3. Choose the connection that your MCP client supports. Both run on the computer with the game. A direct connection opens a local URL while the game runs. The optional stdio client starts on demand and can read saved archives after the game exits.

## Direct HTTP connection

Choose **Copy MCP URL** in Preferences. In the examples below, replace `PASTE_COPIED_URL` with that entire URL and keep the quotes. Run the client on the same computer as the game. Each press generates a separate workspace for that client’s cursors, snapshots and observations. Keep the registered URL across connections and copy a fresh one for each additional client. The plain address shown in Preferences uses a shared workspace. Anyone using the same URL shares that workspace. Saved archives are shared across clients in the same profile. Keep URLs out of shared project files and screenshots. If the clipboard is unavailable, Preferences displays selectable text in a scrollable field. The endpoint is available while the game and its listener are running.

### Codex CLI

Run this in a terminal, then open Codex and use `/mcp` to see the registered server. [Codex MCP guide](https://developers.openai.com/codex/mcp/)

```sh
codex mcp add upload_labs --url "PASTE_COPIED_URL"
```

### Claude Code

Register the server for your user account, then use `/mcp` in Claude Code to check the connection. [Claude Code MCP guide](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add --transport http --scope user upload_labs "PASTE_COPIED_URL"
```

### VS Code

On the computer running the game, choose **MCP: Add Server → HTTP**, paste the full URL, name it `upload_labs` and choose **Global → Copilot Global**. For manual setup, merge this entry into `$COPILOT_HOME/mcp-config.json` or `~/.copilot/mcp-config.json` when `COPILOT_HOME` is unset. [VS Code configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)

```json
{
  "mcpServers": {
    "upload_labs": {
      "type": "http",
      "url": "PASTE_COPIED_URL",
      "tools": ["*"]
    }
  }
}
```

For an existing VS Code editor configuration in `mcp.json`, keep its `servers` root and use `"upload_labs": {"type":"http","url":"PASTE_COPIED_URL"}` inside it. Choose one configuration to avoid registering the same server twice. A remote extension host or container has its own loopback interface.

### Cursor

Open `.cursor/mcp.json` in your home directory. Create the file with the example below, or add `upload_labs` to the existing `mcpServers` object. [Cursor MCP configuration](https://cursor.com/docs/context/mcp)

```json
{
  "mcpServers": {
    "upload_labs": {
      "url": "PASTE_COPIED_URL"
    }
  }
}
```

### Check the first connection

With the game desktop open, ask your assistant: “Use upload_labs to call get_status. If it is ready, use list_groups to count my hacking nodes.” Expect `ready` and the count for the current desktop. If the connection fails, compare the client URL with the listening port in Preferences. [Connection diagnostics](#diagnose-a-failed-connection)

## Stdio, offline archives and doctor

1. In Preferences click **Prepare local client**. This explicitly copies and verifies the bundled program, the host’s Godot runtime and its license notices into a host-specific directory under the game profile’s `upload-labs-mcp/clients`. Wait for **Local client ready**. The mod starts no helper during installation.
2. Click **Copy stdio configuration**. In **Claude Desktop on Windows**, open **Settings → Developer → Edit Config**, add the copied `upload_labs` entry under `mcpServers`, save, then fully quit and reopen Claude Desktop. For VS Code Copilot Global, keep the copied `mcpServers.upload_labs` entry including `command` and `args`. Add `"type": "stdio"` and `"tools": ["*"]` inside that entry and restart the server. An existing editor-only configuration uses `servers.upload_labs` instead. Preserve each array element as one argument so spaces and Unicode in the profile path survive. [MCP guide to local clients](https://modelcontextprotocol.io/docs/develop/connect-local-servers) · [VS Code configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)
3. Click **Copy doctor command**. Run it in PowerShell on Windows or a shell on Linux. Append `--json` for the machine-readable report. Keep this report and the copied URL private. Redact profile paths and workspace keys before sharing screenshots. The output includes the runtime and server versions, the selected settings and archive paths, endpoint or connection stage, and the next action. A ready desktop exits with 0. The game can be closed when diagnosing the connection, reading resources and prompts, listing archives or reopening an archive for analysis.

On Windows the client launches the bundled EXE directly. Under Proton the mod prepares the Linux executable and translates the active game’s profile to the host filesystem. On Linux and Proton the generated command invokes `/bin/sh` with the packaged launcher and a literal executable path. The launcher sets the user's execute permission if necessary and replaces itself with the Godot process. A filesystem mounted `noexec` can still serve direct HTTP. Use a Steam library on an executable filesystem for the local client.

### Optional cleanup of older local clients

After an update, choose **Prepare local client** and **Copy doctor command**. Close the game and all MCP clients that use this installation. Append a space and `--prune-client` to the copied command, then run it in a terminal. The command already ends in `doctor`. Add `--json` for the structured report.

Cleanup keeps the active program and the most recently activated distinct predecessor, including after a rollback. It verifies the marker records and program hashes, removes obsolete records and their unneeded packs, and skips unrelated files. The settings and archive paths cannot redirect cleanup. Ordinary preparation and doctor checks keep all generations. Cleanup relies on you closing other clients first. It cannot detect every process using an older pack.

The report lists removed packs, markers and bytes, retained versions and skipped files. With `--prune-client`, the exit code indicates cleanup success even if the game is offline. If the maintenance lock remains after a crash, close the game and clients and inspect the indicated `.native-client-lock` directory. Only remove it if it is empty and no preparation or cleanup is active.

### Paths and precedence

The generated command passes `--settings` and `--archives` explicitly. These correspond to **Copy settings path** and the game profile’s `upload-labs-mcp/archives-v2` directory. Consequently, multiple libraries and other installed copies of the game do not compete for selection. Use the configuration generated in the save/profile you intend to query. A custom Proton prefix needs its actual `STEAM_COMPAT_DATA_PATH` visible to the game so that the Windows and Linux paths can be matched.

For manual commands the helper chooses `--settings FILE`, then `UPLOAD_LABS_MCP_SETTINGS`, then an explicit Proton prefix and detected Steam installations. A selected file controls both the enabled flag and port. A missing explicitly named file or an invalid file returns `invalid_config`, even with a port override. When no settings file is specified or discovered, the helper uses `UPLOAD_LABS_MCP_PORT` or defaults to `37689`. `--archives DIR` overrides the archive directory next to the selected settings. The native helper also looks for older schema-1 archives in `%LOCALAPPDATA%\Upload Labs MCP\snapshots` on Windows or `$XDG_STATE_HOME/upload-labs-mcp/snapshots` on Linux. An empty Linux state variable defaults to `~/.local/state`. The game and helper share new archives in the active game profile. Automatic discovery ignores empty or relative roots and never substitutes the current directory for a missing profile. Without a usable archive root, pass an explicit absolute `--archives DIR` to save. Legacy locations are read-only.

| Configuration | Coverage |
| --- | --- |
| CachyOS, system Steam, Windows game under Proton | Reference game configuration. The generated client uses host Linux paths in the selected Proton prefix. See the verification record for actual game and release ZIP checks. |
| Windows x86-64 | Windows portable runtime and a real inherited-pipe test in the packaged CI matrix. A Windows Steam gameplay session requires separate verification. |
| Native Linux x86-64 | Packaged client exercised on a Linux host. The game’s native Steam depot has a separate gameplay verification gate. |
| Steam Flatpak, Snap, external libraries, non-default prefixes | The generated config targets the active profile. Host client access to the profile and execution on its mount are required. Live Flatpak and Snap installations remain experimental. |
| Other host architectures | Use direct HTTP if the game and adapter run there. The bundled local clients target x86-64. |

The full release gate records distinguish synthetic desktops, shipped artifacts and actual game runs. [Candidate checks](rc-0.3.1.md)

## Diagnose a failed connection

| Result | Next action |
| --- | --- |
| Settings panel is missing | Check the in-game loader list, restart after subscription, remove duplicate manual or unpacked copies, and open the desktop’s Preferences. |
| Cannot bind the configured port | Apply an unused local port. Copy the new HTTP URL into the client. A prepared stdio client reads the active profile settings. |
| `disabled`, `invalid_config`, `ambiguous_installation` | Compare the selected path with **Copy settings path**. Enable the server and apply the port in the active profile. |
| `not_listening`, `timeout` or `connection_lost` | Open the game, check listening status and port, then retry after the current load. |
| Desktop loading or adapter incompatible | Finish loading, resume the simulation if required, and check the game version against the adapter report. Inspect live groups if the status advertises live reads. |
| The local client bundle is missing or fails a checksum | Reinstall the complete Workshop ZIP and press **Prepare local client** again. A failed update keeps the last verified installation. If an already-installed directory is corrupt, close that helper and move only the directory named in the error aside before retrying. |
| Proton host path unavailable | Check that Steam supplied a matching `STEAM_COMPAT_DATA_PATH` to the game. The panel verifies the two names identify the same directory. Direct HTTP remains available while resolving the profile. |
| Clipboard unavailable | The panel selects the value in the text box below the message. Scroll to review it and copy the selection manually. Keep URLs and paths private. |
| `archive_busy` | Retry after any save finishes. Run the copied doctor command to locate `.native-write-lock`. If a crash left it behind, close the game and all clients and remove only the empty lock directory. A file or link there requires manual inspection. |
| Old results or missing archives in another client | Check its workspace URL and profile archive directory. Temporary snapshots and watches belong to the client workspace. Use an explicit archive for a later process or game session. |

## Update, roll back or remove

Close the game, let Steam update the Workshop item or replace the manual ZIP, then restart. The game profile retains its settings and archive directory. Direct HTTP clients can keep the same keyed URL if the port matches. For stdio, choose **Prepare local client**, then restart the client using its existing configuration. Preparation keeps the executable and bootstrap pack at the registered path and verifies the new program pack by SHA-256 before activating it. A running helper can finish using the previous version. To roll back between bundled builds using the same runtime and profile, reinstall the previous ZIP, prepare it again and restart the client. If the runtime or profile changes, copy the new configuration and replace the registration. Version 0.1.0 uses the original Python companion and has no built-in HTTP endpoint.

### Switch from the 0.1.0 Python companion

The published Python 0.1.0 companion can still read the legacy bridge. Its doctor can report `version_mismatch` with a 0.2.0 or newer bridge even when reads succeed. Run the bundled doctor from Preferences and verify `get_status` and `list_groups` in your client. Steam updates the mod in the game. Your assistant keeps its existing launch command until you change its registration. [Original 0.1.0 installation](https://pypi.org/project/upload-labs-mcp/0.1.0/)

1. In the loaded desktop, keep **MCP Server** enabled. Choose **Copy MCP URL** for a direct connection, or **Prepare local client** and **Copy stdio configuration** for offline archive access.
2. In your assistant’s MCP settings, replace the `upload_labs` entry that runs `uvx upload-labs-mcp@0.1.0` or the executable in your Python environment. If you used the 0.1.0 CLI instructions, first run `codex mcp remove upload_labs` or `claude mcp remove upload_labs --scope user` in the corresponding client’s terminal. Then register the copied URL under the same name. For a JSON configuration, replace just the old `upload_labs` object with the new HTTP or stdio entry. [HTTP setup by client](#direct-http-connection) · [Bundled stdio setup](#stdio-offline-archives-and-doctor)
3. Restart the assistant. This ends its old stdio process. If you launched a separate companion in a terminal, stop that instance with Ctrl+C. With a game desktop open, call `get_status()` through the new registration and check for `ready`.
4. Once the new connection works, use the matching cleanup step below. To remove the Python server without replacing it, remove the old registration and restart the assistant before cleaning up.

| How you installed 0.1.0 | How to remove the Python companion |
| --- | --- |
| The recommended `uvx upload-labs-mcp@0.1.0` command | Removing the registration completes the uninstall. The assistant used `uvx` to launch the companion on demand. |
| Wheel in the original guide’s `.venv` | Open a terminal in the folder containing that specific `.venv` and run `uv pip uninstall --python .venv upload-labs-mcp` on Windows or Linux. For a different environment, replace `.venv` with its quoted absolute path. |
| Persistent tool installed with `uv tool install` | Run `uv tool uninstall upload-labs-mcp`. |

Keep the saved snapshot files in their original directory so the bundled client can find them. [Archive paths](#paths-and-precedence) · [uv package removal](https://docs.astral.sh/uv/pip/packages/#uninstalling-a-package) · [uv tool commands](https://docs.astral.sh/uv/reference/cli/#uv-tool-uninstall)

### Remove the mod

To remove the mod, disable it in game, exit, unsubscribe or remove the manual ZIP, and unregister the MCP entry. With all local clients stopped, its host-specific helper directories can be removed from `upload-labs-mcp/clients`. Keep any archives you want under `archives-v2` or the legacy snapshot location. Game saves share the enclosing profile directory.

## Build a candidate

Building requires Python 3.11+ and the Godot 4.7.2 editor on the developer machine. Run `uv sync --locked` and `uv run --locked python scripts/pinned_godot.py` or set `GODOT_BIN` to a matching editor. Download the official 4.7.2 export template TPZ or supply the extracted `linux_release.x86_64` and `windows_release_x86_64.exe`. The builder verifies the TPZ when supplied and the SHA-256 of both selected engines in all modes. The bootstrap PCK selects the active program pack. The program PCK contains the native scripts and catalog used in the mod. Engine notices and the mod’s MIT license are included. [Godot template release](https://github.com/godotengine/godot-builds/releases/tag/4.7.2-stable) · [Godot license](https://godotengine.org/license/)

```sh
uv run --managed-python --python 3.11.16 --no-project python scripts/build_rc.py --templates /path/to/Godot_v4.7.2-stable_export_templates.tpz --out dist/rc
UPLOAD_LABS_TEST_MOD_ZIP="$PWD/dist/rc/EgorFedorov-UploadLabsMCP.zip" \
  uv run --locked python -m unittest discover -s tests -p test_packaged_client.py -v
```

The build script creates both packs and the complete ZIP twice, compares SHA-256 and writes the verified ZIP and `SHA256SUMS`. The package gate mounts this ZIP through Godot, prepares the host client, runs doctor, exchanges live JSON-RPC messages over inherited OS pipes and checks EOF shutdown. The official MCP SDK then reopens a frozen archive produced by the 0.1.0 companion, checks a named resource and reads a new archive in a fresh native process. Release CI repeats the check on Windows and Linux. Publishing uses the reviewed artifact. [Release procedure](launch.md)
