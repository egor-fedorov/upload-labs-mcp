"""Locate the settings shared with the Upload Labs mod in its Proton prefix."""

import json
import os
import re
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

APP_ID = "3606890"
DEFAULT_PORT = 37689
SETTINGS = Path(
    "pfx/drive_c/users/steamuser/AppData/Roaming/Upload Labs/upload-labs-mcp.json"
)


class BridgeError(ToolError):
    """An actionable error which MCP reports to the calling client."""


class GameOffline(BridgeError):
    """The bridge is disabled or no mod is listening."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _settings_file() -> Path | None:
    if prefix := os.environ.get("STEAM_COMPAT_DATA_PATH"):
        return Path(prefix) / SETTINGS

    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    roots = (
        data / "Steam",
        home / ".steam/steam",
        home / ".var/app/com.valvesoftware.Steam/data/Steam",
    )
    visited = set()
    for root in roots:
        steamapps = root.resolve() / "steamapps"
        if steamapps in visited or not steamapps.is_dir():
            continue
        visited.add(steamapps)
        if (steamapps / f"appmanifest_{APP_ID}.acf").is_file():
            return steamapps / "compatdata" / APP_ID / SETTINGS
        folders = steamapps / "libraryfolders.vdf"
        if folders.is_file():
            for path in re.findall(
                r'^\s*"path"\s+"((?:\\.|[^"\\])*)"', folders.read_text(), re.MULTILINE
            ):
                library = Path(re.sub(r'\\(["\\])', r"\1", path)) / "steamapps"
                if (library / f"appmanifest_{APP_ID}.acf").is_file():
                    return library / "compatdata" / APP_ID / SETTINGS
    return None


def game_port() -> int:
    try:
        path = _settings_file()
        if path is not None and path.is_file():
            settings = json.loads(path.read_text(encoding="utf-8"))
            if (
                not isinstance(settings, dict)
                or type(settings.get("enabled")) is not bool
            ):
                raise ValueError
            port = settings.get("port")
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError
            if not settings["enabled"]:
                raise GameOffline(
                    "disabled", "The MCP server is disabled in Upload Labs preferences."
                )
            return port
    except (OSError, ValueError) as exc:
        raise BridgeError(
            "Cannot read Upload Labs settings. Open Preferences and apply the port again."
        ) from exc

    value = os.environ.get("UPLOAD_LABS_MCP_PORT", str(DEFAULT_PORT))
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 65535:
        raise BridgeError("UPLOAD_LABS_MCP_PORT must be an integer from 1 to 65535.")
    return int(value)
