extends SceneTree
## Mount the shipped ZIP through Godot and run the same installer as Preferences.

const MOD := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/"

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2 or not ProjectSettings.load_resource_pack(args[0]):
		print(JSON.stringify({"error": "Could not mount the test ZIP."}))
		quit(1)
		return
	var actual := ProjectSettings.globalize_path("user://").replace("\\", "/").trim_suffix("/")
	var expected := args[1].replace("\\", "/").trim_suffix("/")
	if actual.to_lower() != expected.to_lower():
		print(JSON.stringify({"error": "Expected isolated profile %s, got %s" % [expected, actual]}))
		quit(1)
		return
	var script = load(MOD + "client_installer.gd")
	var installer = script.new()
	var version = JSON.parse_string(FileAccess.get_file_as_string(MOD + "manifest.json")).version_number
	var message: String = installer.configure(version, "user://upload-labs-mcp.json")
	var already: bool = installer.installed()
	if message.is_empty():
		message = installer.prepare()
	var result := {"error": message, "already_installed": already, "version": version}
	if message.is_empty():
		result["config"] = installer.configuration()
		result["doctor"] = installer.doctor_command()
	print(JSON.stringify(result))
	quit(0 if message.is_empty() else 1)
