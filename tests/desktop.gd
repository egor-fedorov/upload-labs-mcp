extends SceneTree
## Disposable scene for exercising the real mod with a local MCP client.

class GameGlobals extends Node:
	var desktop: Node

class Desktop extends Node:
	var windows := Node.new()

class GameData extends Node:
	var windows := {
		"uplink": {"category": "network"}, "payload": {"category": "hacking"},
		"lab": {"category": "research"}, "reactor": {"category": &"mod_power"},
		"group": {"category": "utility"}, "unused": {"category": "factory"},
	}

class GameWindow extends Control:
	var window := "fixture"
	var containers := []
	var paused := false

class Frame extends GameWindow:
	var custom_name := "Production"

	func get_selection() -> Array:
		var members := [self]
		for candidate in get_parent().get_children():
			if candidate != self and get_rect().encloses(candidate.get_rect()):
				members.append(candidate)
		return members

class Port extends Node:
	var id: String
	var resource := "text"
	var input: Node
	var outputs := []
	var count := 0.0
	var production := 2.5
	# Some game objects do not expose a required amount.

var bridge := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/mod_main.gd").new()
var settings_container := VBoxContainer.new()
var globals := GameGlobals.new()
var windows: Node
var source: Port
var right: Port


func _initialize() -> void:
	var data := GameData.new()
	data.name = "Data"
	root.add_child(data)
	globals.name = "Globals"
	root.add_child(globals)
	root.add_child(bridge)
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
			make_desktop()
		"ring":
			make_ring(1000)
		"hub":
			var hub := _add_port("Hub", "out", "output")
			for i in range(1000):
				var leaf := _add_port("Leaf%d" % i, "in", "input")
				hub.outputs.append(leaf)
				leaf.input = hub
		"mutate_hub":
			windows.get_node("Leaf998").queue_free()
			windows.get_node("Leaf999").paused = true
			_add_port("LateArrival", "in", "input")
		"expire":
			bridge.pager.expire_idle(Time.get_ticks_msec() + 120001)
		"long_name":
			windows.get_node("FrameA").custom_name = "猫".repeat(6000)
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
		"scopes":
			_make_scopes()
		"move":
			windows.get_node("Hack").position.x = 250
		"delete_frame":
			windows.get_node("FrameA").queue_free()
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
	windows.add_child(window)
	return _attach_port(window, port_id, direction)


func _attach_port(window: GameWindow, port_id: String, direction: String) -> Port:
	var port := Port.new()
	port.id = port_id
	port.name = direction
	port.add_to_group(direction)
	window.add_child(port)
	window.containers.append(port)
	return port


func _make_scopes() -> void:
	var network := _add_port("Network", "out", "output")
	var hack_in := _add_port("Hack", "in", "input")
	var hack_out := _attach_port(hack_in.get_parent(), "out", "output")
	var research := _add_port("Research", "in", "input")
	network.outputs.append(hack_in)
	hack_in.input = network
	hack_out.outputs.append(research)
	research.input = hack_out
	var modded := _add_port("Modded", "in", "input")
	var research_out := _attach_port(research.get_parent(), "out", "output")
	research_out.outputs.append(modded)
	modded.input = research_out
	_add_port("Isolated", "out", "output")
	_add_port("Unknown", "in", "input")

	var layout := {
		"Network": ["uplink", 10], "Hack": ["payload", 55], "Research": ["lab", 150],
		"Isolated": ["payload", 180], "Unknown": ["unknown", 240], "Modded": ["reactor", 260],
	}
	for key in layout:
		var window: GameWindow = windows.get_node(NodePath(key))
		window.window = layout[key][0]
		window.position.x = layout[key][1]
		window.size = Vector2(5, 5)
	for key in ["FrameA", "FrameB"]:
		var frame := Frame.new()
		frame.window = "group"
		frame.name = key
		frame.position.x = 0 if key == "FrameA" else 40
		frame.size = Vector2(100 if key == "FrameA" else 160, 30)
		windows.add_child(frame)


func make_desktop() -> void:
	var desktop := Desktop.new()
	windows = desktop.windows
	desktop.add_child(windows)
	root.add_child(desktop)
	globals.desktop = desktop


func make_ring(count: int) -> void:
	var nodes := []
	for i in range(count):
		var w := GameWindow.new()
		w.name = "Node%d" % i
		windows.add_child(w)
		nodes.append(w)
		for j in range(4):
			_attach_port(w, "p%d" % j, "input" if j < 2 else "output")
	for i in range(count):
		for j in range(2):
			var output: Port = nodes[i].containers[2 + j]
			var target: Port = nodes[(i + j + 1) % count].containers[j]
			output.outputs.append(target)
			target.input = output
