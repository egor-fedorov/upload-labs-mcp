# Installation and connection diagnostics

## Start with the packaged pair

Follow the [Workshop and companion quick start](../README.md#install-the-mcp-companion) for a pinned, cross-platform installation. The same computer runs the game and your stdio MCP client.

For a manual install, download the ZIP, wheel and `SHA256SUMS` from the [release](https://github.com/egor-fedorov/upload-labs-mcp/releases/tag/v0.1.0). In Steam open **Upload Labs → Manage → Browse local files**. Place the intact ZIP in the `mods` directory next to the executable. Skip this copy when subscribed through Workshop.

To install a downloaded wheel in a dedicated environment, run `uv venv --python 3.14` and `uv pip install ./upload_labs_mcp-0.1.0-py3-none-any.whl` in the same directory. Use the absolute path to `.venv/Scripts/upload-labs-mcp.exe` on Windows or `.venv/bin/upload-labs-mcp` on Linux as your MCP client command. Restart the game, load a desktop and enable **Settings → Preferences → MCP Server**. Run the same command with `doctor` to check the selected settings, port and versions. The initial port is `37689`. Press **Enter** or **Apply** after changing the port.

## MCP client configuration

Run the MCP client and game on the same computer. First run `uvx upload-labs-mcp@0.1.0 doctor` in a terminal and check for `ready`. The client launches the same command without `doctor`. The companion requires Python 3.11 or newer. To select a specific interpreter, put `--python` and `3.14` before the package argument.

**Claude Desktop and Cursor** use an `mcpServers` entry. Merge it into the existing Claude Desktop configuration under **Settings → Developer → Edit Config**, or into Cursor’s user `~/.cursor/mcp.json`. Restart the client or reload its configured servers.

```json
{
  "mcpServers": {
    "upload_labs": {
      "command": "uvx",
      "args": ["upload-labs-mcp@0.1.0"]
    }
  }
}
```

If a desktop application cannot find `uvx`, use the absolute path printed by `(Get-Command uvx).Source` in PowerShell or `command -v uvx` on Linux. For example, a Windows JSON command can use `"C:/Users/YOUR_NAME/.local/bin/uvx.exe"`. [Claude Desktop local servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers) · [Cursor MCP setup](https://cursor.com/docs/context/mcp)

**Claude Code** can register the stdio server from a terminal.

```sh
claude mcp add --transport stdio --scope user upload_labs -- uvx upload-labs-mcp@0.1.0
```

Check the entry with `claude mcp get upload_labs`. [Claude Code MCP guide](https://code.claude.com/docs/en/mcp)

**VS Code** uses a `servers` object in `.vscode/mcp.json` or the editor-managed user MCP configuration.

```json
{
  "servers": {
    "upload_labs": {
      "type": "stdio",
      "command": "uvx",
      "args": ["upload-labs-mcp@0.1.0"]
    }
  }
}
```

Use **MCP: List Servers** to start the entry, then ask for `get_status()` and `list_groups()`. [VS Code configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)

**GitHub wheel alternative.** To launch the exact wheel from GitHub use the following diagnostic command. For stdio clients, use the same executable and arguments through `upload-labs-mcp`.

```sh
uvx --python 3.14 --from https://github.com/egor-fedorov/upload-labs-mcp/releases/download/v0.1.0/upload_labs_mcp-0.1.0-py3-none-any.whl upload-labs-mcp doctor
```

## Installation matrix

| Configuration | Evidence |
| --- | --- |
| Windows, Steam | Clean Windows runner with the installed wheel and a packaged Godot fixture. A native Windows Steam game session remains unverified. |
| CachyOS, system Steam, Windows depot under Proton | Reference setup on build 26834449, game 3.0.16, embedded Godot 4.7.2, bundled Godot Mod Loader 7.0.1. The installed depot is 3606891. |
| Additional Steam libraries and custom Proton prefix | Discovery is covered by fixtures. Set `STEAM_COMPAT_DATA_PATH` when launching the MCP process against a separate prefix. |
| Native Linux depot | Experimental. Steam lists depot 3606892 with executable `Upload Labs.x86_64`. Native settings discovery is tested on fixtures. The isolated anonymous SteamCMD attempt for the RC received a license error for the public Linux manifest. A real licensed native run is outstanding. |
| Ubuntu Steam Snap | Experimental. Fixtures cover the Snap data directory, an additional Steam library, Proton discovery and duplicate installations. |
| Steam Flatpak | Experimental. Discovery covers the application-specific Steam roots and Linux data directory on fixtures. Real Flatpak startup and external-library permissions remain unverified. |

With Flatpak or Snap, `~/.local/share/Steam` may point into the sandbox while `/home` points to `/var/home`. In this layout, doctor reports the sandbox's settings file for the native Linux game. Linux fixtures cover both combinations of symlinks.

Both Valve depots use app ID `3606890`. Installation metadata identifies the active depot, and the resolver checks for its executable. On the reference machine, the native data directory exists alongside the installed Windows build because it contains schematics and Steam Cloud metadata. A directory alone cannot identify the active runtime. See the [Godot data path rules](https://docs.godotengine.org/en/stable/tutorials/io/data_paths.html), [Proton prefix locations](https://github.com/ValveSoftware/Proton/wiki/Proton-FAQ#how-does-proton-manage-wine-prefixes) and [Steam Flatpak external-library guidance](https://github.com/flathub/com.valvesoftware.Steam/wiki#i-want-to-add-external-disk-for-steam-libraries).

## Select a profile

Explicit settings paths select a profile for both stdio and diagnostics. Pass the path as an argument to your MCP server command or set `UPLOAD_LABS_MCP_SETTINGS` in the server's environment.

```bash
.venv/bin/upload-labs-mcp --settings "/absolute/path/to/upload-labs-mcp.json"
.venv/bin/upload-labs-mcp doctor --settings "/absolute/path/to/upload-labs-mcp.json" --json
```

Both `upload-labs-mcp --settings FILE doctor --json` and `upload-labs-mcp doctor --settings FILE --json` check one profile. Use `upload-labs-mcp --version` to print the companion version even with the game closed.

The resolver uses these sources in order.

1. `--settings` or `UPLOAD_LABS_MCP_SETTINGS`. An explicit missing, malformed or unreadable file produces `invalid_config`.
2. `STEAM_COMPAT_DATA_PATH`, pointing at a Proton prefix's parent directory containing `pfx`. The settings file is `pfx/drive_c/users/steamuser/AppData/Roaming/Upload Labs/upload-labs-mcp.json`.
3. Steam library discovery. `UPLOAD_LABS_MCP_STEAM_ROOT` selects a directory containing `steamapps` and its library list. On Windows the resolver uses the current user’s Steam registry path and Program Files, follows libraryfolders.vdf and reads `%APPDATA%\Upload Labs\upload-labs-mcp.json`. Saved analysis archives default to `%LOCALAPPDATA%\Upload Labs MCP\snapshots`. On Linux the default search includes `$XDG_DATA_HOME/Steam`, `~/.steam/steam`, the Snap library under `~/snap/steam/common/.local/share/Steam`, and the Steam Flatpak roots under `~/.var/app/com.valvesoftware.Steam`. The resolver checks each listed library, deduplicates aliases and reports multiple valid installations. For Proton, it uses `steamapps/compatdata/3606890`. For native Linux it uses `$XDG_DATA_HOME/Upload Labs/upload-labs-mcp.json` in the matching host, Flatpak or Snap data directory. When the variable is missing or empty, the default host `XDG_DATA_HOME` is `~/.local/share`.

Saved settings determine the port and whether the bridge is enabled. When the discovered profile has no settings file, `UPLOAD_LABS_MCP_PORT` supplies the port, followed by default `37689`. Enter a decimal port between 1 and 65535. A saved disabled flag suppresses the connection attempt. Each tool call reads the current settings so port changes are effective in the same MCP session.

## Use the doctor report

`upload-labs-mcp doctor --json` returns the discovered game directories, builds, manual, unpacked and Workshop mod copies, Python package and SDK versions, selected settings path, enabled state, port, its source, and the result of one four-second loopback probe. A ready desktop exits with 0. Other outcomes exit with 1. Run this command from the same environment as the MCP client.

| Stage or code | Next action |
| --- | --- |
| `invalid_config` | Read the reported path. Correct the explicit path, fix Steam library access, or apply a valid port in game to rewrite malformed mod settings. |
| `ambiguous_installation` | Inspect the listed executables and specify the active profile with `--settings`. |
| `disabled` | Enable the bridge in game. |
| `not_listening` | Start the game, verify that the mod is installed once, and compare the selected port to Preferences. |
| `loading` | Load a desktop and repeat the check. |
| `timeout` or `connection_lost` | Retry after loading and check whether the game has stopped or the port changed. |
| `protocol_mismatch` or `invalid_reply` | Confirm that the listener on the selected port is Upload Labs. |
| `version_mismatch` | Compare the wheel version, on-disk ZIP versions and the running mod. Reinstall the matching pair and restart the game and MCP client. |
| `adapter_incompatible` or `consistency_unavailable` | Read the expected and running game versions and the adapter message. For a version mismatch, try the live graph tools if the desktop is ready. For a stopped or altered timer, resume the simulation or inspect mods that change tick scheduling. Stored snapshots can still be analyzed offline. |

## Update, roll back or remove

Keep the previous wheel and a backup of the current ZIP outside all mod discovery directories. Close the game, replace the ZIP in `mods`, update the same venv with `.venv/bin/python -m pip install --upgrade /path/to/the/new.whl`, restart the game and reconnect the MCP client. The JSON file in game user data holds the enabled switch and port across updates. Compare `doctor` output before and after the change.

When switching from an unpublished development build, use the ZIP and wheel from the same build even if the old version number is equal or higher. Replace the ZIP and install the exact wheel in a fresh venv, or run `.venv/bin/python -m pip install --force-reinstall ./upload_labs_mcp-0.1.0-py3-none-any.whl` in the dedicated environment. Restart the game and reconnect the client.

If both `Egorf-UploadLabsMCP` and `EgorFedorov-UploadLabsMCP` appear, move the legacy ZIP outside `mods`. A Workshop subscription and a manual ZIP can also supply duplicate copies. Manage the subscription in Steam. Roll back by restoring the previous ZIP and wheel as a pair.

To remove the integration, disable the in-game listener, close the game, remove the mod ZIP or unsubscribe from its Workshop item, unregister the stdio server in the client, and uninstall the package from its environment. User settings and any explicitly archived snapshots can be kept for a later installation. Avoid removing the game's data directory, which also holds saves and schematics.

## Candidate build

In a Python environment containing `setuptools==84.2.1`, run `python scripts/build_rc.py --out dist/rc-0.1.0`. The command builds two wheel source copies and two deterministic ZIPs, verifies package versions and hashes, and writes the pair and `SHA256SUMS` into the chosen directory. Use a clean destination for a different version. The candidate uses the same three-part numeric version in both packages because the bundled loader validates that format. Identify local candidate iterations by commit and SHA-256. A version tag is only needed when preparing a GitHub Release.
