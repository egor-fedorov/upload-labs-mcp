extends SceneTree
## Build-time only. Package source paths verbatim for both host templates.

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
		quit(2)
		return
	var sources: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
	var packer := PCKPacker.new()
	var result := packer.pck_start(args[1])
	var paths := sources.keys()
	paths.sort()
	for path in paths:
		if result == OK:
			result = packer.add_file(path, sources[path])
	if result == OK:
		result = packer.flush()
	if result != OK:
		printerr("Cannot build companion PCK: ", error_string(result))
	quit(0 if result == OK else 1)
