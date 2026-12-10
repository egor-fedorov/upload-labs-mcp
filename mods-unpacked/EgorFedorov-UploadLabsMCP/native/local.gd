extends RefCounted
## Native entry points for selecting storage and resolving the game's local bridge.

const Discovery := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/discovery.gd")


static func legacy_dirs() -> Array:
	var discovery := Discovery.new()
	var roots := []
	var state := discovery.pick("XDG_STATE_HOME", discovery.pick("HOME", "").path_join(".local/state"))
	var prefix := discovery.pick("STEAM_COMPAT_DATA_PATH", "")
	if discovery.windows:
		var data := discovery.pick("LOCALAPPDATA", discovery.home.path_join("AppData/Local"))
		roots.append(data.path_join("Upload Labs MCP/snapshots"))
		# When the game runs in Proton, 0.1.0's Linux client saved in the host's XDG root.
		if not prefix.is_empty() or discovery.env.has("WINEPREFIX") or DirAccess.dir_exists_absolute("Z:/"):
			var host_state := state.replace("\\", "/")
			if host_state.begins_with("/"):
				host_state = "Z:" + host_state
			if host_state.to_upper().begins_with("Z:/"):
				roots.append(host_state.path_join("upload-labs-mcp/snapshots"))
	else:
		if state.is_absolute_path():
			roots.append(state.path_join("upload-labs-mcp/snapshots"))
		if not prefix.is_empty():
			roots.append(prefix.path_join("pfx/drive_c/users/steamuser/AppData/Local/Upload Labs MCP/snapshots"))
	return roots


static func resolve(explicit: String = "", inventory: bool = false) -> Dictionary:
	return Discovery.new().resolve(explicit, inventory)


static func settings_path(explicit: String) -> String:
	var report := resolve(explicit)
	var path = report.settings_file
	return path if path is String else OS.get_data_dir().path_join(Discovery.SETTINGS)


static func connection(explicit: String) -> Dictionary:
	var report := resolve(explicit)
	if report.enabled is bool and not report.enabled and not report.has("error"):
		report.merge(problem("disabled", "Enable the MCP server in Upload Labs Preferences.", "settings"))
	return report


static func problem(code: String, message: String, stage: String) -> Dictionary:
	return {"error": {"code": code, "message": message, "stage": stage}}
