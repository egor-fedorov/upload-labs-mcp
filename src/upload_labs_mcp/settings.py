"""Resolve the local game bridge and explain the choice to the CLI and the MCP server."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

APP_ID = "3606890"
DEFAULT_PORT = 37689
FILENAME = "upload-labs-mcp.json"
SETTINGS = Path("pfx/drive_c/users/steamuser/AppData/Roaming/Upload Labs") / FILENAME
_VDF_TOKEN = re.compile(r'\s+|//[^\n]*|"((?:\\.|[^"\\])*)"|[{}]')
WINDOWS = sys.platform == "win32"


class BridgeError(ToolError):
    """An actionable error which MCP reports to the calling client."""


class GameOffline(BridgeError):
    """The bridge is disabled or no mod is listening."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = self.code = reason
        self.stage = "settings" if reason == "disabled" else "connect"


class ConfigurationError(BridgeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.stage = "settings"


@dataclass(frozen=True)
class Installation:
    steamapps: Path
    directory: Path
    runtime: str
    build: str | None
    settings: Path | None
    usable: bool


@dataclass
class Connection:
    settings: Path | None = None
    settings_source: str = "none"
    port: int | None = None
    port_source: str | None = None
    enabled: bool | None = None
    installs: list[Installation] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    error: ConfigurationError | None = None


def _read_file(path: Path, limit: int) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path.name} must be a regular file")
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds {limit} bytes")
    return data.decode("utf-8-sig")


def _vdf(path: Path) -> dict:
    """Parse the quoted KeyValues subset used by appmanifest and libraryfolders."""
    data = _read_file(path, 1024 * 1024)
    root: dict = {}
    stack = [root]
    key = None
    pos = 0
    while pos < len(data):
        match = _VDF_TOKEN.match(data, pos)
        if match is None:
            raise ValueError("unrecognized VDF token")
        token = match.group()
        pos = match.end()
        if token.isspace() or token.startswith("//"):
            continue
        if token == "{":
            if key is None or len(stack) >= 16:
                raise ValueError("invalid VDF section")
            child: dict = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif token == "}":
            if len(stack) == 1 or key is not None:
                raise ValueError("invalid VDF nesting")
            stack.pop()
        else:
            value = re.sub(r'\\(["\\])', r"\1", match[1])
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
    if key is not None or len(stack) != 1:
        raise ValueError("incomplete VDF file")
    return root


def _libraries(root: Path, issues: list[str]):
    yield root / "steamapps"
    path = root / "steamapps/libraryfolders.vdf"
    try:
        sections = _vdf(path)["libraryfolders"]
        if not isinstance(sections, dict):
            raise ValueError("libraryfolders must be a section")
        for key, entry in sections.items():
            if key.isdecimal():
                value = entry.get("path") if isinstance(entry, dict) else entry
                if isinstance(value, str) and Path(value).is_absolute():
                    yield Path(value) / "steamapps"
    except FileNotFoundError:
        pass
    except (OSError, KeyError, ValueError) as exc:
        issues.append(f"Cannot read Steam libraries from {path}: {exc}")


def _installation(steamapps: Path, data: Path, issues: list[str]) -> Installation | None:
    manifest = steamapps / f"appmanifest_{APP_ID}.acf"
    try:
        app = _vdf(manifest)["AppState"]
        if not isinstance(app, dict) or app.get("appid") != APP_ID:
            raise ValueError("unexpected app ID")
        dirname = app["installdir"]
        if (
            not isinstance(dirname, str)
            or not dirname
            or Path(dirname).name != dirname
            or dirname in {".", ".."}
        ):
            raise ValueError("invalid installation directory")
        directory = steamapps / "common" / dirname
        depots = app.get("InstalledDepots", {})
        if not isinstance(depots, dict):
            raise ValueError("invalid InstalledDepots section")
        windows = (directory / "Upload Labs.exe").is_file()
        linux = (directory / "Upload Labs.x86_64").is_file()
        if "3606891" in depots or "3606892" in depots:
            windows = windows and "3606891" in depots
            linux = linux and "3606892" in depots
        if windows != linux:
            if windows:
                runtime = "windows" if WINDOWS else "proton"
            else:
                runtime = "native"
            settings = data / "Upload Labs" / FILENAME
            if runtime == "proton":
                settings = steamapps / "compatdata" / APP_ID / SETTINGS
            elif WINDOWS and runtime == "native":
                issues.append(f"{directory}: the Linux executable cannot run on Windows")
                return Installation(steamapps, directory, runtime, app.get("buildid"), None, False)
            return Installation(steamapps, directory, runtime, app.get("buildid"), settings, True)
        runtime = "ambiguous" if windows else "missing"
        issues.append(
            f"{directory}: {'two installed runtimes' if windows else 'no matching game executable'}"
        )
        return Installation(steamapps, directory, runtime, app.get("buildid"), None, False)
    except FileNotFoundError:
        return None
    except (OSError, KeyError, ValueError) as exc:
        issues.append(f"Cannot read installation from {manifest}: {exc}")
        return Installation(steamapps, steamapps / "common", "unknown", None, None, False)


def _windows_steam_root() -> Path | None:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                value, _ = winreg.QueryValueEx(key, "SteamPath")
            if isinstance(value, str) and Path(value).is_absolute():
                return Path(value)
        except OSError:
            pass
    return None


def _windows_data(env: Mapping[str, str], home: Path | None) -> Path:
    return Path(env["APPDATA"]) if env.get("APPDATA") else (home or Path.home()) / "AppData/Roaming"


def discover(env: Mapping[str, str], home: Path | None, issues: list[str]) -> list[Installation]:
    override = env.get("UPLOAD_LABS_MCP_STEAM_ROOT")
    sandbox_roots: dict[Path, Path] = {}
    if WINDOWS:
        data = _windows_data(env, home)
        if override:
            roots = [(Path(override).expanduser(), data)]
        else:
            program_files = Path(
                env.get("ProgramFiles(x86)") or env.get("ProgramFiles") or r"C:\Program Files (x86)"
            )
            roots = [(program_files / "Steam", data)]
            if registered := _windows_steam_root():
                roots.insert(0, (registered, data))
    else:
        home = home or Path.home()
        data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
        # Match the resolved Steam root even when /home is an alias for /var/home.
        sandbox_home = Path(os.path.realpath(home))
        flatpak = sandbox_home / ".var/app/com.valvesoftware.Steam"
        snap_data = sandbox_home / "snap/steam/common/.local/share"
        sandbox_roots = {
            flatpak / "data/Steam": flatpak / "data",
            flatpak / ".local/share/Steam": flatpak / ".local/share",
            snap_data / "Steam": snap_data,
        }
        if override:
            root = Path(override).expanduser()
            roots = [(root, sandbox_roots.get(root, data))]
        else:
            roots = [(data / "Steam", data), (home / ".steam/steam", data), *sandbox_roots.items()]
    installs = []
    visited = set()
    for root, user_data in roots:
        try:
            owner = root.resolve()
        except (OSError, RuntimeError) as exc:
            issues.append(f"Cannot resolve {root}: {exc}")
            continue
        # The host Steam alias can resolve into a sandboxed Steam install.
        user_data = sandbox_roots.get(owner, user_data)
        for location in _libraries(root, issues):
            try:
                canonical = location.resolve()
            except (OSError, RuntimeError) as exc:
                issues.append(f"Cannot resolve {location}: {exc}")
                continue
            if canonical in visited:
                continue
            visited.add(canonical)
            install = _installation(canonical, user_data, issues)
            if install:
                installs.append(install)
    return installs


def resolve_connection(
    *,
    settings: Path | None = None,
    inventory: bool = False,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Connection:
    """Read fresh preferences; doctor can request all detected installations as well."""
    env = os.environ if env is None else env
    conn = Connection()
    explicit = settings if settings is not None else env.get("UPLOAD_LABS_MCP_SETTINGS")
    prefix = None if WINDOWS else env.get("STEAM_COMPAT_DATA_PATH")
    if inventory or not (explicit or prefix):
        try:
            conn.installs = discover(env, home, conn.issues)
        except RuntimeError as exc:
            # An explicit settings file still works when the client omits the user profile.
            conn.issues.append(f"Cannot locate the Steam profile: {exc}")
    if explicit:
        conn.settings = Path(explicit).expanduser()
        conn.settings_source = "explicit"
    elif prefix:
        conn.settings = Path(prefix).expanduser() / SETTINGS
        conn.settings_source = "proton_prefix"
    else:
        viable = [install for install in conn.installs if install.usable]
        if len(viable) > 1 or any(i.runtime == "ambiguous" for i in conn.installs):
            conn.error = ConfigurationError(
                "ambiguous_installation",
                "Multiple Upload Labs installations are possible. Set UPLOAD_LABS_MCP_SETTINGS to the active settings file.",
            )
            return conn
        if viable:
            conn.settings = viable[0].settings
            conn.settings_source = viable[0].runtime
        elif conn.installs or conn.issues:
            conn.error = ConfigurationError(
                "invalid_config",
                "Steam installation data is incomplete. Check your Steam library or set UPLOAD_LABS_MCP_SETTINGS.",
            )
            return conn
        elif WINDOWS:
            data = _windows_data(env, home)
            conn.settings = data / "Upload Labs" / FILENAME
            conn.settings_source = "windows"
    if conn.settings:
        try:
            config = json.loads(_read_file(conn.settings, 64 * 1024))
            if not isinstance(config, dict) or type(config.get("enabled")) is not bool:
                raise ValueError("expected a boolean enabled field")
            port = config.get("port")
            if type(port) is float and port.is_integer() and 1 <= port <= 65535:
                port = int(port)
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError("expected integer port from 1 to 65535")
            conn.port, conn.port_source, conn.enabled = port, "settings", config["enabled"]
            return conn
        except FileNotFoundError:
            if explicit:
                conn.error = ConfigurationError(
                    "invalid_config",
                    f"Settings file {conn.settings} does not exist. Correct the explicit path or apply the port in Preferences.",
                )
                return conn
        except (OSError, ValueError) as exc:
            conn.error = ConfigurationError(
                "invalid_config",
                f"Cannot read {conn.settings}: {exc}. Open Upload Labs Preferences and apply the port again.",
            )
            return conn
    value = env.get("UPLOAD_LABS_MCP_PORT")
    if value is None:
        conn.port, conn.port_source = DEFAULT_PORT, "default"
    else:
        digits = value.lstrip("0")
        if re.fullmatch(r"[0-9]{1,5}", digits) and int(digits) <= 65535:
            conn.port, conn.port_source = int(digits), "environment"
        else:
            conn.error = ConfigurationError(
                "invalid_config", "Set UPLOAD_LABS_MCP_PORT to an integer from 1 to 65535."
            )
    return conn


def game_port() -> int:
    conn = resolve_connection()
    if conn.error:
        raise conn.error
    if conn.enabled is False:
        raise GameOffline("disabled", "The MCP server is disabled in Upload Labs preferences.")
    assert conn.port is not None
    return conn.port
