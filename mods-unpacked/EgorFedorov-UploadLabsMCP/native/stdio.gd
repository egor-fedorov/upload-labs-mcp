extends SceneTree
## Source entry point for running the same client in a Godot development editor.
const Runtime := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/stdio_runtime.gd")
var client := Runtime.new()

func _initialize() -> void:
	client.start(self)

func _process(delta: float) -> bool:
	return client.poll(delta)

func _finalize() -> void:
	client.close()
