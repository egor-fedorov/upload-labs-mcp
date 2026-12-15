extends RefCounted
## Bounded Steam KeyValues + manifest discovery for the native helper's settings and doctor.

const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const Inventory := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/discovery_inventory.gd")
const APP_ID := "3606890"
const SETTINGS := "Upload Labs/upload-labs-mcp.json"
const PREFIX_SETTINGS := "pfx/drive_c/users/steamuser/AppData/Roaming/" + SETTINGS
const ENV_KEYS := [
	"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles", "SystemRoot",
	"XDG_DATA_HOME", "XDG_STATE_HOME", "STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_CLIENT_INSTALL_PATH", "WINEPREFIX",
	"UPLOAD_LABS_MCP_SETTINGS", "UPLOAD_LABS_MCP_STEAM_ROOT", "UPLOAD_LABS_MCP_PORT",
]
const VDF_TOKEN := r'\G(?:\s++|//[^\n]*|"((?:\\.|[^"\\]++)*)"|[{}])'
var env: Dictionary
var windows: bool
var registered: String
var home: String
var canonical_paths := {}


func _init(environment_: Variant = null, platform: String = OS.get_name(), registered_root: String = "") -> void:
	env = {}
	if environment_ is Dictionary:
		env = environment_
	else:
		for key in ENV_KEYS:
			if OS.has_environment(key):
				env[key] = OS.get_environment(key)
	windows = platform == "Windows"
	registered = registered_root
	home = directory("USERPROFILE", directory("HOME")) if windows else directory("HOME")


# Never let an automatic root resolve against the launching client's working directory.
static func absolute(path: String) -> bool:
	if OS.get_name() == "Windows":
		var norm := path.replace("\\", "/")
		return norm.begins_with("//") or (norm.length() >= 3 and norm.substr(1, 2) == ":/" and norm[0].to_lower() in "abcdefghijklmnopqrstuvwxyz")
	return path.begins_with("/")


func directory(key: String, fallback: String = "") -> String:
	var raw := pick(key, "")
	return raw if absolute(raw) else fallback


func under_home(relative: String) -> String:
	return home.path_join(relative) if not home.is_empty() else ""


func user_data_dir() -> String:
	if windows:
		return directory("APPDATA", under_home("AppData/Roaming"))
	return directory("XDG_DATA_HOME", under_home(".local/share"))


func pick(key: String, fallback: String) -> String:
	var raw = env.get(key)
	return str(raw) if raw is String and not raw.is_empty() else fallback


func expand(value: String) -> String:
	if value == "~":
		return home
	if value.begins_with("~/"):
		return home.path_join(value.substr(2)).simplify_path() if not home.is_empty() else ""
	return value.replace("\\", "/").simplify_path() if windows else value.simplify_path()


static func _present(path: String) -> bool:
	var parent := DirAccess.open(path.get_base_dir())
	return parent != null and (parent.file_exists(path.get_file()) or parent.dir_exists(path.get_file()) or parent.is_link(path.get_file()))


static func read_bounded(path: String, limit: int) -> Dictionary:
	if not _present(path):
		return {"missing": true}
	if DirAccess.dir_exists_absolute(path):
		return {"error": "expected a regular file"}
	var size := FileAccess.get_size(path)
	if size <= 0 or size > limit:
		return {"error": "expected a nonempty regular file within %d bytes" % limit}
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null or file.get_length() != size:
		return {"error": "could not open the file"}
	var bytes := file.get_buffer(size)
	if bytes.size() != size or file.get_length() != size:
		return {"error": "file changed while reading"}
	if bytes.size() >= 3 and bytes[0] == 239 and bytes[1] == 187 and bytes[2] == 191:
		bytes = bytes.slice(3)
	return {"bytes": bytes}


static func read_settings(path: String) -> Dictionary:
	var input := read_bounded(path, 65536)
	if not input.has("bytes"):
		return input
	var cfg = Wire.parse_bytes(input.bytes).get("result")
	if not cfg is Dictionary or not cfg.get("enabled") is bool:
		return {"error": "invalid settings"}
	var port = Wire.integral(cfg.get("port"))
	if not port is int or port < 1 or port > 65535:
		return {"error": "invalid port"}
	return {"enabled": cfg.enabled, "port": port}


static func vdf(path: String) -> Dictionary:
	var contents := read_bounded(path, 1024 * 1024)
	if not contents.has("bytes"):
		return contents
	var bytes: PackedByteArray = contents.bytes
	var text := bytes.get_string_from_utf8()
	if text.to_utf8_buffer() != bytes:
		return {"error": "invalid UTF-8"}
	var pattern := RegEx.create_from_string(VDF_TOKEN)
	var at := 0
	var root := {}
	var parents := [root]
	var key: Variant
	while at < text.length():
		var part := pattern.search(text, at)
		if part == null:
			return {"error": "unrecognized KeyValues token"}
		at = part.get_end()
		var token := part.get_string()
		if token.begins_with('"'):
			var decoded := part.get_string(1).replace(r'\"', '"').replace(r"\\", "\\")
			if key == null:
				key = decoded
			else:
				parents.back()[key] = decoded
				key = null
		elif token == "{":
			if key == null or parents.size() >= 16:
				return {"error": "invalid KeyValues section"}
			var child := {}
			parents.back()[key] = child
			parents.append(child)
			key = null
		elif token == "}":
			if key != null or parents.size() < 2:
				return {"error": "invalid KeyValues nesting"}
			parents.pop_back()
	if parents.size() != 1 or key != null:
		return {"error": "incomplete KeyValues file"}
	return {"data": root}


func _registry_root() -> String:
	if not registered.is_empty() or OS.get_name() != "Windows":
		return registered
	# Reg.exe is a Windows component. No shell is involved in this fixed read.
	var binary := directory("SystemRoot", "C:/Windows").path_join("System32/reg.exe")
	if not FileAccess.file_exists(binary):
		return ""
	var lines := []
	if OS.execute(binary, ["query", "HKCU\\Software\\Valve\\Steam", "/v", "SteamPath"], lines) != 0:
		return ""
	var found := RegEx.create_from_string(r"(?im)^\s*SteamPath\s+REG_SZ\s+([^\r\n]+)").search("\n".join(lines))
	return expand(found.get_string(1).strip_edges()) if found else ""


func _libraries(root: String, issues: Array) -> Array:
	var result := [root.path_join("steamapps")]
	var path := root.path_join("steamapps/libraryfolders.vdf")
	var doc := vdf(path)
	if doc.has("missing"):
		return result
	var sections = doc.get("data", {}).get("libraryfolders")
	if not sections is Dictionary:
		issues.append("Cannot read Steam libraries from %s: %s." % [path, doc.get("error", "missing libraryfolders section")])
		return result
	for key in sections:
		if not RegEx.create_from_string(r"\A[0-9]+\z").search(key):
			continue
		var folder = sections[key]
		var item = folder.get("path") if folder is Dictionary else folder
		if item is String and absolute(item):
			result.append(expand(item).path_join("steamapps"))
	return result


func _install(apps: String, user_data: String, issues: Array) -> Dictionary:
	var manifest := apps.path_join("appmanifest_" + APP_ID + ".acf")
	var result := vdf(manifest)
	if result.has("missing"):
		return {}
	var record := {
		"library": apps.get_base_dir(), "game_directory": apps.path_join("common"),
		"runtime": "unknown", "build": null, "executable_found": false, "settings_file": null, "mods": [],
	}
	var app = result.get("data", {}).get("AppState")
	var directory = app.get("installdir") if app is Dictionary else null
	var depots = app.get("InstalledDepots", {}) if app is Dictionary else null
	if not app is Dictionary or app.get("appid") != APP_ID or not directory is String or directory in ["", ".", ".."] or directory.contains("/") or directory.contains("\\") or not depots is Dictionary:
		issues.append("Cannot read installation from %s: %s." % [manifest, result.get("error", "invalid AppState")])
		return record
	var game: String = apps.path_join("common").path_join(directory)
	record.game_directory = game
	record.build = app.get("buildid")
	var win := FileAccess.file_exists(game.path_join("Upload Labs.exe"))
	var linux := FileAccess.file_exists(game.path_join("Upload Labs.x86_64"))
	if depots.has("3606891") or depots.has("3606892"):
		win = win and depots.has("3606891")
		linux = linux and depots.has("3606892")
	if win == linux:
		record.runtime = "ambiguous" if win else "missing"
		issues.append("%s: %s." % [game, "two installed runtimes" if win else "no matching game executable"])
		return record
	record.runtime = ("windows" if windows else "proton") if win else "native"
	if windows and linux:
		issues.append("%s: the Linux executable cannot run on Windows." % game)
		return record
	record.executable_found = true
	if record.runtime == "proton":
		record.settings_file = apps.path_join("compatdata").path_join(APP_ID).path_join(PREFIX_SETTINGS)
	elif not user_data.is_empty():
		record.settings_file = user_data.path_join(SETTINGS)
	return record


func _canonical_dir(path: String, depth: int = 0) -> String:
	# DirAccess.get_current_dir preserves an alias; inspect each component so
	# /home aliases and Steam symlinks resolve to the sandbox that owns settings.
	var clean := path.simplify_path()
	var parent := clean.get_base_dir()
	var name_ := clean.get_file()
	if parent == clean or parent.is_empty() or name_.is_empty() or depth > 64:
		return clean
	if canonical_paths.has(clean):
		return canonical_paths[clean]
	var resolved_parent := _canonical_dir(parent, depth + 1)
	var result := resolved_parent.path_join(name_)
	var dir := DirAccess.open(resolved_parent)
	if dir and dir.is_link(name_):
		var target := dir.read_link(name_)
		if not target.is_absolute_path():
			target = resolved_parent.path_join(target)
		result = _canonical_dir(target, depth + 1)
	canonical_paths[clean] = result
	return result


func discover(issues: Array, inventory: bool) -> Array:
	var roots := []
	var sandbox := {}
	var data := user_data_dir()
	var override := pick("UPLOAD_LABS_MCP_STEAM_ROOT", "")
	if windows:
		if override.is_empty():
			var configured := _registry_root()
			if absolute(configured):
				roots.append(configured)
			var programs := directory("ProgramFiles(x86)", directory("ProgramFiles", "C:/Program Files (x86)"))
			if absolute(programs):
				roots.append(programs.path_join("Steam"))
	else:
		if not home.is_empty():
			var physical_home := _canonical_dir(home)
			for rel in [".var/app/com.valvesoftware.Steam/data", ".var/app/com.valvesoftware.Steam/.local/share", "snap/steam/common/.local/share"]:
				var store := physical_home.path_join(rel)
				sandbox[_canonical_dir(store.path_join("Steam"))] = store
		if override.is_empty():
			if not data.is_empty():
				roots.append(data.path_join("Steam"))
			if not home.is_empty():
				roots.append(home.path_join(".steam/steam"))
			roots.append_array(sandbox.keys())
			var steam := directory("STEAM_COMPAT_CLIENT_INSTALL_PATH")
			if not steam.is_empty():
				roots.append(steam)
	if not override.is_empty():
		var resolved := expand(override)
		if not absolute(resolved):
			issues.append("Set UPLOAD_LABS_MCP_STEAM_ROOT to an absolute path.")
			return []
		roots = [resolved]
	var out := []
	var visited := {}
	for root in roots:
		var owner := _canonical_dir(root)
		var user_data: String = sandbox.get(owner, data)
		for location in _libraries(root, issues):
			var apps := _canonical_dir(location)
			if visited.has(apps):
				continue
			visited[apps] = true
			var record := _install(apps, user_data, issues)
			if not record.is_empty():
				if inventory and record.executable_found:
					record.mods = Inventory.inspect_install(apps, record.game_directory, issues)
				out.append(record)
	return out


static func _invalid(result: Dictionary, hint: String, code: String = "invalid_config") -> Dictionary:
	result.error = {"stage": "settings", "code": code, "message": hint}
	return result


func resolve(explicit: String = "", inventory: bool = false) -> Dictionary:
	var result := {
		"host": "127.0.0.1", "port": null, "port_source": null, "settings_file": null,
		"settings_source": "none", "enabled": null, "installations": [], "issues": [],
	}
	var configured := explicit if not explicit.is_empty() else pick("UPLOAD_LABS_MCP_SETTINGS", "")
	var prefix := "" if windows else directory("STEAM_COMPAT_DATA_PATH")
	if inventory or (configured.is_empty() and prefix.is_empty()):
		result.installations = discover(result.issues, inventory)
	if not configured.is_empty():
		result.settings_file = expand(configured)
		if result.settings_file.is_empty():
			return _invalid(result, "Cannot expand the settings path without a user profile. Specify an absolute path.")
		result.settings_source = "explicit"
	elif not prefix.is_empty():
		result.settings_file = expand(prefix).path_join(PREFIX_SETTINGS)
		result.settings_source = "proton_prefix"
	else:
		var usable := []
		for install in result.installations:
			if install.runtime == "ambiguous":
				return _invalid(result, "Two Upload Labs runtimes are installed. Set UPLOAD_LABS_MCP_SETTINGS to the active settings file.", "ambiguous_installation")
			if install.executable_found:
				usable.append(install)
		if usable.size() > 1:
			return _invalid(result, "Multiple Upload Labs installations were found. Set UPLOAD_LABS_MCP_SETTINGS to the active settings file.", "ambiguous_installation")
		if usable.size() == 1:
			result.settings_file = usable[0].settings_file
			result.settings_source = usable[0].runtime
		elif not result.installations.is_empty() or not result.issues.is_empty():
			return _invalid(result, "Steam installation data is incomplete. Check your Steam library or set UPLOAD_LABS_MCP_SETTINGS.")
		elif windows and not user_data_dir().is_empty():
			result.settings_file = user_data_dir().path_join(SETTINGS)
			result.settings_source = "windows"
	if result.settings_file != null:
		var cfg := read_settings(result.settings_file)
		if not cfg.has("missing"):
			if cfg.has("error"):
				return _invalid(result, "Cannot read valid settings. Apply the port in Upload Labs Preferences and check the local doctor report.")
			result.port = cfg.port
			result.enabled = cfg.enabled
			result.port_source = "settings"
			return result
		if not configured.is_empty():
			return _invalid(result, "Settings file does not exist. Correct the explicit path or apply Preferences.")
	if env.has("UPLOAD_LABS_MCP_PORT"):
		var digits := str(env.UPLOAD_LABS_MCP_PORT).lstrip("0")
		if not RegEx.create_from_string(r"\A[0-9]{1,5}\z").search(digits) or digits.to_int() > 65535:
			return _invalid(result, "Set UPLOAD_LABS_MCP_PORT to an integer from 1 to 65535.")
		result.port = digits.to_int()
		result.port_source = "environment"
	else:
		result.port = 37689
		result.port_source = "default"
	return result
