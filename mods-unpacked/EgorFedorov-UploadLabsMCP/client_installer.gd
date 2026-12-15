extends RefCounted
## Copies the host client only on the player's explicit request. No process is started.

const Store := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/client_store.gd")
const Activation := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/activation.gd")
const BUNDLE := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/companion"
const INSTALL := "user://upload-labs-mcp/clients"
const ARCHIVES := "user://upload-labs-mcp/archives-v2"
const CHUNK := 1024 * 1024
const MAX_FILE := 128 * 1024 * 1024
const NOTICES := ["MCP-LICENSE.txt", "Godot-LICENSE.txt", "Godot-COPYRIGHT.txt"]

var host := ""
var root := ""
var host_root := ""
var settings := ""
var archives := ""
var version := ""
var fingerprint := ""
var files := {}
var targets := {}


static func host_path(game_path: String) -> String:
	var path := game_path.replace("\\", "/")
	if OS.get_name() != "Windows":
		return path
	var prefix := OS.get_environment("STEAM_COMPAT_DATA_PATH").replace("\\", "/")
	return settings_path(path, prefix)


static func settings_path(game_path: String, compatdata: String) -> String:
	if OS.get_name() != "Windows":
		return game_path
	var path := game_path.replace("\\", "/")
	if path.to_lower().begins_with("z:/"):
		return path.substr(2)
	if not path.to_lower().begins_with("c:/"):
		return game_path
	var prefix := compatdata.trim_prefix("Z:").trim_prefix("z:")
	if not prefix.begins_with("/"):
		return game_path
	var host := prefix.path_join("pfx/drive_c").path_join(path.substr(3))
	# Compare the nearest existing parent, including fresh installs with no client directory yet.
	var windows_dir := path.get_base_dir()
	var host_dir := host.get_base_dir()
	while not DirAccess.dir_exists_absolute(windows_dir) and windows_dir.length() > 3:
		windows_dir = windows_dir.get_base_dir()
		host_dir = host_dir.get_base_dir()
	var directory := DirAccess.open(windows_dir)
	if directory != null and directory.is_equivalent(windows_dir, "Z:" + host_dir):
		return host
	return game_path


func configure(mod_version: String, settings_file: String) -> String:
	version = mod_version
	root = ProjectSettings.globalize_path(INSTALL)
	host_root = host_path(root)
	settings = host_path(ProjectSettings.globalize_path(settings_file))
	archives = host_path(ProjectSettings.globalize_path(ARCHIVES))
	var proton := OS.get_name() == "Windows" and (OS.has_environment("STEAM_COMPAT_DATA_PATH") or OS.has_environment("WINEPREFIX"))
	if not OS.has_feature("x86_64"):
		return "The local client is available for x86-64 Linux and Windows. Connect using the MCP URL."
	if OS.get_name() == "Linux" or proton:
		if not host_root.begins_with("/") or not settings.begins_with("/") or not archives.begins_with("/"):
			return "Cannot resolve the Proton profile to a host path. Use the MCP URL or check STEAM_COMPAT_DATA_PATH."
		host = "linux-x86_64"
	elif OS.get_name() == "Windows":
		host = "windows-x86_64"
	else:
		return "The local client is available for x86-64 Linux and Windows. Connect using the MCP URL."
	targets = {"bootstrap.bin": "analyzer.pck"}
	targets[host + ".bin"] = "analyzer.exe" if host == "windows-x86_64" else "analyzer"
	if host == "linux-x86_64":
		targets["launch.sh"] = "launch.sh"
	for name in NOTICES:
		targets[name] = name
	var descriptor := FileAccess.open(BUNDLE.path_join("bundle.json"), FileAccess.READ)
	if descriptor == null or descriptor.get_length() > 8192:
		return "The local client bundle is missing. Install the complete Workshop ZIP to prepare it."
	var text := descriptor.get_as_text()
	var metadata = JSON.parse_string(text)
	if not metadata is Dictionary or metadata.get("format") != 1 or metadata.get("version") != version or not metadata.get("files") is Dictionary:
		return "The local client manifest does not match the installed mod. Reinstall the complete ZIP."
	for key in targets.keys() + ["program.bin"]:
		var file = metadata.files.get(key)
		if not file is Dictionary or not file.get("sha256") is String or file.sha256.length() != 64 or not file.sha256.is_valid_hex_number(false):
			return "The local client has an invalid checksum in its manifest."
		if not (file.get("size") is float or file.get("size") is int) or file.size != floor(file.size) or file.size <= 0 or file.size > MAX_FILE:
			return "The local client has an invalid size in its manifest."
	files = metadata.files
	fingerprint = files["program.bin"].sha256
	return ""


func _plain_file(directory: DirAccess, target: String) -> bool:
	return directory.file_exists(target) and not directory.is_link(target)


func installed() -> bool:
	if fingerprint.is_empty():
		return false
	var parent := DirAccess.open(root)
	if parent == null or parent.is_link(_runtime_name()):
		return false
	var directory := DirAccess.open(root.path_join(_runtime_name()))
	if directory == null or directory.is_link("programs") or Activation.digest(directory, Activation.latest(directory)) != fingerprint:
		return false
	for key in targets:
		if not _plain_file(directory, targets[key]):
			return false
	return directory.change_dir("programs") == OK and _plain_file(directory, fingerprint + ".pck")


func _runtime_name() -> String:
	return host + "-v1"


func prepare() -> String:
	if fingerprint.is_empty():
		return "The client bundle could not be opened."
	# The game user-data directory can itself be mounted by Steam. Disallow redirected
	# descendants in the subtree in which this installer creates and renames files.
	var parent := DirAccess.open(ProjectSettings.globalize_path("user://"))
	for name in ["upload-labs-mcp", "clients"]:
		if parent == null or parent.is_link(name):
			return "The local client directory is unavailable or redirected."
		if not parent.dir_exists(name) and parent.make_dir(name) != OK and not parent.dir_exists(name):
			return "Cannot create the local client directory."
		if parent.change_dir(name) != OK:
			return "Cannot open the local client directory."
	var runtime := _runtime_name()
	if parent.is_link(runtime):
		return "The installed client directory is redirected."
	var final := root.path_join(runtime)
	var preparation := _verify_existing(final) if parent.dir_exists(runtime) else _install_runtime(parent, runtime)
	if not preparation.is_empty():
		return preparation
	var dir := DirAccess.open(final)
	if dir == null or dir.is_link("programs"):
		return "Cannot open the local client program directory."
	var problem := Store.acquire(dir)
	if not problem.is_empty():
		return problem
	var result := _activate(dir, final)
	var unlocked := Store.release(dir)
	return result if unlocked.is_empty() else unlocked


func _activate(dir: DirAccess, final: String) -> String:
	if not dir.dir_exists("programs") and dir.make_dir("programs") != OK and not dir.dir_exists("programs"):
		return "Cannot create the local client program directory."
	var programs := DirAccess.open(final.path_join("programs"))
	var name_ := fingerprint + ".pck"
	if programs == null or programs.is_link(name_):
		return "The local program path is unavailable or redirected."
	var staged := ".prepare-" + Crypto.new().generate_random_bytes(16).hex_encode()
	if not programs.file_exists(name_):
		var error := _copy_verified("program.bin", programs.get_current_dir().path_join(staged))
		if error.is_empty() and not programs.file_exists(name_) and programs.rename(staged, name_) != OK and not programs.file_exists(name_):
			error = "Cannot install the verified program."
		if programs.file_exists(staged):
			programs.remove(staged)
		if not error.is_empty():
			return error
	if not _plain_file(programs, name_) or FileAccess.get_sha256(programs.get_current_dir().path_join(name_)) != fingerprint:
		return "The prepared program failed verification. Move the damaged pack aside and prepare again."
	var previous := Activation.latest(dir)
	if Activation.digest(dir, previous) == fingerprint:
		return ""
	var generation := 1 if previous.is_empty() else previous.substr(2, 16).to_int() + 1
	var marker := "g-%016d-" % generation + Crypto.new().generate_random_bytes(16).hex_encode()
	var file := FileAccess.open(final.path_join(staged), FileAccess.WRITE)
	if file == null:
		return "Cannot write the active program record."
	var written := file.store_string(fingerprint)
	file.flush()
	var write_error := file.get_error()
	file.close()
	if not written or write_error != OK or dir.rename(staged, marker) != OK:
		dir.remove(staged)
		return "Cannot activate the verified program. The previous preparation is available."
	return ""


func _install_runtime(parent: DirAccess, runtime: String) -> String:
	var temp_name := ".prepare-" + Crypto.new().generate_random_bytes(16).hex_encode()
	if parent.make_dir(temp_name) != OK:
		return "Cannot create the staging directory."
	var temp := root.path_join(temp_name)
	var error := ""
	for key in targets:
		error = _copy_verified(key, temp.path_join(targets[key]))
		if not error.is_empty():
			break
	if error.is_empty() and parent.rename(temp_name, runtime) != OK:
		error = _verify_existing(root.path_join(runtime)) if parent.dir_exists(runtime) and not parent.is_link(runtime) else "Cannot activate the verified runtime."
	if parent.dir_exists(temp_name):
		for name_ in targets.values():
			var path := temp.path_join(name_)
			if FileAccess.file_exists(path):
				DirAccess.remove_absolute(path)
		parent.remove(temp_name)
	return error


func _verify_existing(path: String) -> String:
	var dir := DirAccess.open(path)
	for key in targets:
		var name: String = targets[key]
		if dir == null or not _plain_file(dir, name) or FileAccess.get_sha256(path.path_join(name)) != files[key].sha256:
			return "An existing client file failed verification. Move this directory aside, then prepare again: " + host_root.path_join(_runtime_name())
	return ""


func _copy_verified(key: String, destination: String) -> String:
	var source := FileAccess.open(BUNDLE.path_join(key), FileAccess.READ)
	if source == null or source.get_length() != int(files[key].size):
		return "The Workshop bundle is incomplete: " + key
	var output := FileAccess.open(destination, FileAccess.WRITE)
	if output == null:
		return "Cannot write " + destination
	var left := source.get_length()
	var hash := HashingContext.new()
	hash.start(HashingContext.HASH_SHA256)
	while left > 0:
		var chunk := source.get_buffer(mini(CHUNK, left))
		if chunk.is_empty() or not output.store_buffer(chunk):
			return "Failed to copy " + key
		left -= chunk.size()
		hash.update(chunk)
	output.flush()
	if output.get_error() != OK or hash.finish().hex_encode() != files[key].sha256:
		return "The local client copy failed verification: " + key
	output.close()
	return ""


func configuration() -> Dictionary:
	var directory := host_root.path_join(_runtime_name())
	var args: Array = ["--settings", settings, "--archives", archives]
	if host == "linux-x86_64":
		return {"command": "/bin/sh", "args": [directory.path_join("launch.sh"), directory.path_join("analyzer")] + args}
	return {"command": directory.path_join("analyzer.exe"), "args": ["--headless", "--no-header", "--"] + args}


func doctor_command() -> String:
	var cfg := configuration()
	var words: Array = [cfg.command] + cfg.args + ["doctor"]
	if host == "windows-x86_64":
		var escaped := PackedStringArray()
		for value: String in words:
			escaped.append("'" + value.replace("'", "''") + "'")
		return "& " + " ".join(escaped)
	var quoted := PackedStringArray()
	for value: String in words:
		quoted.append("'" + value.replace("'", "'\"'\"'") + "'")
	return " ".join(quoted)
