extends RefCounted

const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")

static func environment(name_: String, fallback: String) -> String:
	var value := OS.get_environment(name_)
	return value if not value.is_empty() else fallback

static func legacy_dirs() -> Array:
	if OS.get_name() == "Windows":
		var base := OS.get_environment("LOCALAPPDATA")
		return [base.path_join("Upload Labs MCP/snapshots")] if not base.is_empty() else []
	var state := environment("XDG_STATE_HOME", OS.get_environment("HOME").path_join(".local/state"))
	return [state.path_join("upload-labs-mcp/snapshots")]

static func settings_path(explicit: String) -> String:
	if not explicit.is_empty():
		return explicit
	return environment("UPLOAD_LABS_MCP_SETTINGS", OS.get_data_dir().path_join("Upload Labs/upload-labs-mcp.json"))

static func connection(path: String) -> Dictionary:
	var env_port := OS.get_environment("UPLOAD_LABS_MCP_PORT")
	if not FileAccess.file_exists(path):
		if not env_port.is_empty() and env_port.is_valid_int() and env_port.to_int() >= 1 and env_port.to_int() <= 65535:
			return {"port": env_port.to_int()}
		return problem("settings_missing", "Apply the MCP settings in Preferences or pass --settings FILE.", "settings")
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null or file.get_length() > 8192:
		return problem("config_invalid", "The settings file is unreadable or oversized.", "settings")
	var raw := Wire.parse_bytes(file.get_buffer(file.get_length()))
	var cfg = raw.get("result")
	if not cfg is Dictionary or not cfg.get("enabled") is bool or not cfg.get("port") is int or cfg.port < 1 or cfg.port > 65535:
		return problem("config_invalid", "Apply valid MCP settings in the game.", "settings")
	if not cfg.enabled:
		return problem("disabled", "Enable the MCP server in Preferences.", "settings")
	return {"port": cfg.port}

static func problem(code: String, message: String, stage: String) -> Dictionary:
	return {"error": {"code": code, "message": message, "stage": stage}}
