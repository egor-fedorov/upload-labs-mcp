class_name FactoryAnalyzerBootstrap
extends SceneTree
## Stable launch ABI. Only the prepared, content-addressed program is activated.
const Activation := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/activation.gd")
var client: RefCounted

func _initialize() -> void:
	var root := OS.get_executable_path().get_base_dir()
	var dir := DirAccess.open(root)
	if dir != null and not dir.is_link("programs"):
		var key := Activation.digest(dir, Activation.latest(dir))
		if not key.is_empty() and dir.change_dir("programs") == OK:
			var name_ := key + ".pck"
			var file := dir.get_current_dir().path_join(name_)
			if not dir.is_link(name_) and FileAccess.get_size(file) > 0 and FileAccess.get_size(file) <= 16 * 1024 * 1024 and FileAccess.get_sha256(file) == key and ProjectSettings.load_resource_pack(file):
				var script: Script = load("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/stdio_runtime.gd")
				if script and script.can_instantiate():
					client = script.new()
					client.start(self)
					return
	printerr("Cannot open the active Factory Analyzer program. Prepare the local client again in Preferences.")
	quit(2)

func _process(delta: float) -> bool:
	return client.poll(delta) if client != null else false

func _finalize() -> void:
	if client != null:
		client.close()
