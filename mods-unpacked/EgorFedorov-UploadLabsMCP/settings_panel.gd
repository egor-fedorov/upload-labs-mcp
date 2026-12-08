extends VBoxContainer


func configure(version: String, settings_file: String) -> void:
	$Title.text = "MCP Server  v%s" % version
	var doctor: Button = $CopyRow/Doctor
	doctor.tooltip_text = "uvx upload-labs-mcp@%s doctor" % version
	doctor.pressed.connect(func(): _copy(doctor.tooltip_text, "Doctor command copied."))
	var path_button: Button = $CopyRow/SettingsPath
	var game_path := ProjectSettings.globalize_path(settings_file).replace("\\", "/")
	var prefix := OS.get_environment("STEAM_COMPAT_DATA_PATH").replace("\\", "/")
	var host_path := settings_path(game_path, prefix)
	path_button.tooltip_text = host_path
	if OS.get_name() == "Windows" and host_path == game_path and (not prefix.is_empty() or OS.has_environment("WINEPREFIX")):
		path_button.text = "Copy in-game settings path"
	path_button.pressed.connect(func(): _copy(host_path, "Settings path copied."))
	visibility_changed.connect(_refresh_timer)
	_refresh_timer()


static func settings_path(game_path: String, compatdata: String) -> String:
	# Proton's Z: drive exposes the Linux filesystem. Compare the existing parent
	# directories so the path also works before the first settings file is saved.
	if OS.get_name() == "Windows" and game_path.to_lower().begins_with("c:/"):
		var prefix := compatdata.trim_prefix("Z:").trim_prefix("z:")
		if prefix.begins_with("/"):
			var host := prefix.path_join("pfx/drive_c").path_join(game_path.substr(3))
			var directory := DirAccess.open(game_path.get_base_dir())
			if directory != null and directory.is_equivalent(game_path.get_base_dir(), "Z:" + host.get_base_dir()):
				return host
	return game_path


func show_activity(last_request_ms: int) -> void:
	if last_request_ms < 0:
		$Activity.text = "Last request: none"
	else:
		var seconds := floori((Time.get_ticks_msec() - last_request_ms) / 1000.0)
		$Activity.text = "Last request: %d s ago" % seconds


func _refresh_timer() -> void:
	if is_visible_in_tree():
		$ActivityTimer.start()
	else:
		$ActivityTimer.stop()
		$Feedback.hide()


func _copy(value: String, confirmation: String) -> void:
	if DisplayServer.has_feature(DisplayServer.FEATURE_CLIPBOARD):
		DisplayServer.clipboard_set(value)
		$Feedback.text = confirmation
	else:
		$Feedback.text = "Clipboard unavailable. %s" % value
	$Feedback.show()
