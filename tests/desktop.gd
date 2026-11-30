extends SceneTree
## Disposable scene for exercising the real mod with a local MCP client.

class GameGlobals extends Node:
	var desktop: Node

class Desktop extends Node:
	var windows := Node.new()

class GameWindow extends Node:
	var window := "fixture"
	var containers := []
	var paused := false

class Port extends Node:
	var id: String
	var resource := "text"
	var input: Node
	var outputs := []
	var count := 0.0
	var production := 2.5
	# Some game objects do not expose a required amount.

var settings_container := VBoxContainer.new()
var globals := GameGlobals.new()
var windows: Node
var source: Port
var right: Port


func _initialize() -> void:
	globals.name = "Globals"
	root.add_child(globals)
	root.add_child(preload("res://mods-unpacked/Egorf-UploadLabsMCP/mod_main.gd").new())
	var parent: Node = root
	for part in ["Settings", "TabContainer", "Preferences", "MarginContainer"]:
		var child := Control.new()
		child.name = part
		parent.add_child(child)
		parent = child
	settings_container.name = "SettingsContainer"
	parent.add_child(settings_container)


func _process(_delta: float) -> bool:
	# The test requests scene edits here, on the game side, between MCP reads.
	if not FileAccess.file_exists("res://stage"):
		return false
	var stage := FileAccess.get_file_as_string("res://stage")
	var panel := settings_container.get_node_or_null("MCPServerSettings")
	if panel == null:
		return false
	match stage:
		"on", "off":
			panel.get_node("Enabled").button_pressed = stage == "on"
		"inspect":
			pass
		"empty":
			var desktop := Desktop.new()
			windows = desktop.windows
			desktop.add_child(windows)
			root.add_child(desktop)
			globals.desktop = desktop
		"branch":
			source = _add_port("Source", "out", "output")
			var left := _add_port("Left", "in", "input")
			right = _add_port("Right", "in", "input")
			var isolated := GameWindow.new()
			isolated.name = "Isolated"
			windows.add_child(isolated)
			source.outputs.assign([left, right])
			left.input = source
			right.input = source
		"disconnect":
			source.outputs.erase(right)
			right.input = null
		"delete":
			right.get_parent().queue_free()
		_:
			var field: LineEdit = panel.get_node("PortRow/Port")
			field.text = stage.get_slice(" ", 1)
			if stage.begins_with("enter "):
				field.text_submitted.emit(field.text)
			else:
				panel.get_node("PortRow/Apply").pressed.emit()
	var result := FileAccess.open("res://controls.json", FileAccess.WRITE)
	result.store_string(JSON.stringify({
		"enabled": panel.get_node("Enabled").button_pressed,
		"port": panel.get_node("PortRow/Port").text,
		"error": panel.get_node("Error").text,
	}))
	result.close()
	DirAccess.remove_absolute(ProjectSettings.globalize_path("res://stage"))
	return false


func _add_port(node_name: String, port_id: String, direction: String) -> Port:
	var window := GameWindow.new()
	window.name = node_name
	var port := Port.new()
	port.id = port_id
	port.name = direction
	port.add_to_group(direction)
	window.add_child(port)
	window.containers.append(port)
	windows.add_child(window)
	return port
