extends SceneTree
const Discovery := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/discovery.gd")
const Local := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/local.gd")
const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")

func _initialize() -> void:
	var file := FileAccess.get_file_as_bytes(OS.get_cmdline_user_args()[0])
	var cases: Array = Wire.parse_bytes(file).result
	for example in cases:
		var resolver := Discovery.new(example.env, example.get("platform", "Linux"), example.get("registered", ""))
		var report: Dictionary = resolver.resolve(example.get("explicit", ""), example.get("inventory", true))
		report.legacy = Local.legacy_dirs(resolver)
		report.archive = Local.archive_path(example.get("explicit", ""), resolver)
		print(JSON.stringify(report))
	quit()
