extends RefCounted
## Native entry points for selecting storage and resolving the game's local bridge.

const Discovery := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/discovery.gd")


static func legacy_dirs(discovery := Discovery.new()) -> Array:
	var roots := []
	var state := discovery.directory("XDG_STATE_HOME", discovery.under_home(".local/state"))
	var prefix := discovery.directory("STEAM_COMPAT_DATA_PATH")
	if discovery.windows:
		var data := discovery.directory("LOCALAPPDATA", discovery.under_home("AppData/Local"))
		if not data.is_empty():
			roots.append(data.path_join("Upload Labs MCP/snapshots"))
		# Proton passes the Linux host's HOME/XDG paths through to the game.
		if discovery.env.has("STEAM_COMPAT_DATA_PATH") or discovery.env.has("WINEPREFIX") or DirAccess.dir_exists_absolute("Z:/"):
			var host_state := discovery.pick("XDG_STATE_HOME", "").replace("\\", "/")
			var host_home := discovery.pick("HOME", "").replace("\\", "/")
			if not host_state.begins_with("/") and not host_state.to_upper().begins_with("Z:/"):
				host_state = host_home.path_join(".local/state") if not host_home.is_empty() else ""
			if host_state.begins_with("/"):
				host_state = "Z:" + host_state
			if host_state.to_upper().begins_with("Z:/"):
				roots.append(host_state.path_join("upload-labs-mcp/snapshots"))
	else:
		if not state.is_empty():
			roots.append(state.path_join("upload-labs-mcp/snapshots"))
		if not prefix.is_empty():
			roots.append(prefix.path_join("pfx/drive_c/users/steamuser/AppData/Local/Upload Labs MCP/snapshots"))
	return roots


static func resolve(explicit: String = "", inventory: bool = false) -> Dictionary:
	return Discovery.new().resolve(explicit, inventory)


static func archive_path(explicit: String, discovery := Discovery.new()) -> String:
	var report := discovery.resolve(explicit)
	var path = report.settings_file
	var base := ""
	if path is String and not path.is_empty():
		base = path.get_base_dir()
	elif report.settings_source != "explicit" and not discovery.user_data_dir().is_empty():
		base = discovery.user_data_dir().path_join(Discovery.SETTINGS).get_base_dir()
	return base.path_join("upload-labs-mcp/archives-v2") if not base.is_empty() else ""


static func connection(explicit: String) -> Dictionary:
	var report := resolve(explicit)
	if report.enabled is bool and not report.enabled and not report.has("error"):
		report.merge(problem("disabled", "Enable the MCP server in Upload Labs Preferences.", "settings"))
	return report


static func problem(code: String, message: String, stage: String) -> Dictionary:
	return {"error": {"code": code, "message": message, "stage": stage}}
