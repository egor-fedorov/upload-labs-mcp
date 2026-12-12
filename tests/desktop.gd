extends SceneTree
## Disposable scene for exercising the real mod with a local MCP client.

class GameGlobals extends Node:
	var desktop: Node
	var stats := {"elapsed_time": 0.0}

class GameSignals extends Node:
	signal tick
	signal reboot
	signal desktop_ready

class GameAttributes extends Node:
	var tick_speed := 0.05

class Desktop extends Node:
	var windows := Node.new()

class GameData extends Node:
	var resources := {"text": {"type": 0, "print_type": 0, "suffix": "", "name": "Text"}}
	var windows := {
		"uplink": {"category": "network"}, "payload": {"category": "hacking"},
		"lab": {"category": "research"}, "reactor": {"category": &"mod_power"},
		"group": {"category": "utility"}, "unused": {"category": "factory"},
	}

class GameWindow extends Control:
	var window := "fixture"
	var containers := []
	var paused: Variant = false

class Frame extends GameWindow:
	var custom_name := "Production"
	var selections := 0

	func get_selection() -> Array:
		selections += 1
		var members := [self]
		for candidate in get_parent().get_children():
			if candidate != self and get_rect().grow(20).encloses(candidate.get_rect()):
				members.append(candidate)
		return members

class Port extends Node:
	var id: String
	var resource := "text"
	var input: Variant
	var outputs := []
	var count := 0.0
	var production := 2.5
	# Some game objects do not expose a required amount.

class RecipePort extends Node:
	var id := "material"
	var resource := "text"
	var input: Node
	var outputs := []
	var transfer := []
	var count: Variant = 0
	var production: Variant = null
	var required := 2.0

var bridge := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/mod_main.gd").new()
var settings_container := VBoxContainer.new()
var globals := GameGlobals.new()
var windows: Node
var source: Port
var right: Port
var tick_main: Node
var tick_signals := GameSignals.new()


func _initialize() -> void:
	ProjectSettings.set_setting("application/config/version", "3.0.16")
	var attributes := GameAttributes.new()
	attributes.name = "Attributes"
	root.add_child(attributes)
	tick_signals.name = "Signals"
	root.add_child(tick_signals)
	tick_main = preload("res://main.gd").new()
	tick_main.name = "Main"
	root.add_child(tick_main)
	var timer := Timer.new()
	timer.name = "SecTimer"
	timer.process_callback = Timer.TIMER_PROCESS_PHYSICS
	timer.wait_time = 0.05
	timer.autostart = true
	tick_main.add_child(timer)
	timer.timeout.connect(tick_main._on_sec_timer_timeout)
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
		"manual_copy":
			var content := "Long profile path / ".repeat(128) + "Ω"
			panel._show_manual(content)
			var field: TextEdit = panel.get_node("ManualCopy")
			var details := FileAccess.open("res://controls.json", FileAccess.WRITE)
			details.store_string(JSON.stringify({
				"selected": field.get_selected_text() == content, "editable": field.editable,
				"visible": field.visible, "bounded": field.custom_minimum_size.y == 112 and not field.scroll_fit_content_height,
			}))
			details.close()
			DirAccess.remove_absolute(ProjectSettings.globalize_path("res://stage"))
			return false
		"panel_diagnostics":
			var details := FileAccess.open("res://controls.json", FileAccess.WRITE)
			details.store_string(JSON.stringify({
				"title": panel.get_node("Title").text, "activity": panel.get_node("Activity").text,
				"doctor": panel.get_node("CopyRow/Doctor").tooltip_text,
				"path": panel.get_node("CopyRow/SettingsPath").tooltip_text,
			}))
			details.close()
			DirAccess.remove_absolute(ProjectSettings.globalize_path("res://stage"))
			return false
		"inspect":
			pass
		"empty":
			make_desktop()
		"tick_pair":
			source = _add_port("FirstWriter", "a", "output")
			right = _add_port("LastWriter", "b", "input")
			tick_signals.tick.connect(_write_first)
			tick_signals.tick.connect(_write_last)
		"hold_captures":
			bridge.clock.post_tick.disconnect(bridge._capture_waiting)
		"resume_captures":
			bridge.clock.post_tick.connect(bridge._capture_waiting)
		"await_one_request", "await_three_requests":
			var count := 1 if stage == "await_one_request" else 3
			if bridge.captures.pending.size() != count:
				return false
		"deferred_writer":
			tick_signals.tick.connect(_deferred_writer, Object.CONNECT_DEFERRED)
		"extra_timer_listener":
			tick_main.get_node("SecTimer").timeout.connect(_deferred_writer)
		"timer_off":
			tick_main.get_node("SecTimer").stop()
		"recipe", "idle_recipe":
			var machine := preload("res://scenes/windows/window_processor.gd").new()
			machine.name = "Processor"
			windows.add_child(machine)
			machine.component = preload("res://scripts/component.gd").new()
			machine.add_child(machine.component)
			var crafter := preload("res://scenes/windows/window_process.gd").new()
			crafter.name = "Crafter"
			windows.add_child(crafter)
			crafter.process = preload("res://scripts/process.gd").new()
			crafter.add_child(crafter.process)
			if stage == "idle_recipe":
				crafter.process.processing = false
			var material := RecipePort.new()
			material.name = "Material"
			material.add_to_group("input")
			crafter.add_child(material)
			crafter.process.resources.append(material)
			crafter.containers.append(material)
		"rare_numbers":
			var material = windows.get_node("Crafter/Material")
			material.count = 9007199254740993
			material.production = INF
		"invalid_ports":
			windows.get_node("Crafter").containers.append("unexpected")
		"invalid_paused":
			source.get_parent().paused = Resource.new()
		"invalid_input":
			right.input = Resource.new()
		"invalid_output":
			source.outputs.append(Resource.new())
		"undeclared_output":
			var other := Node.new()
			right.get_parent().add_child(other)
			source.outputs.append(other)
		"repeated_endpoint":
			var hub := _add_port("Hub", "out", "output")
			hub.id = "x".repeat(81920)
			for i in range(128):
				var leaf := _add_port("Leaf%d" % i, "in", "input")
				hub.outputs.append(leaf)
				leaf.input = hub
		"shorter_endpoint":
			windows.get_node("Hub").containers[0].id = "猫".repeat(12000)
		"nested_frames":
			_make_scopes()
			for child in windows.get_children():
				child.add_to_group("selectable")
			for key in ["FrameA", "FrameB"]:
				windows.get_node(NodePath(key)).custom_name = key
			for key in ["Outer", "Vacant"]:
				var frame := preload("res://scenes/windows/window_group.gd").new()
				frame.custom_name = key
				frame.name = key
				frame.position = Vector2(-30, -30) if key == "Outer" else Vector2(2000, 0)
				frame.size = Vector2(400, 200)
				frame.add_to_group("selectable")
				windows.add_child(frame)
		"selection_counts":
			var counts := {}
			for frame in windows.get_children():
				if frame is Frame:
					counts[frame.custom_name] = frame.selections
			FileAccess.open("res://selection_counts.json", FileAccess.WRITE).store_string(JSON.stringify(counts))
		"unverified_game":
			ProjectSettings.set_setting("application/config/version", "3.0.17")
		"menu":
			var old = globals.desktop
			globals.desktop = null
			old.queue_free()
		"replace_on_capture":
			tick_signals.tick.connect(_replace_waiting)
		"reboot":
			tick_signals.reboot.emit()
		"desktop_ready":
			tick_signals.desktop_ready.emit()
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
		"inconsistent":
			source.outputs.erase(right)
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


func _replace_waiting() -> void:
	if not bridge.captures.pending.is_empty():
		tick_signals.tick.disconnect(_replace_waiting)
		globals.desktop.queue_free()
		make_desktop()


func _write_first() -> void:
	source.count = tick_main.revision


func _write_last() -> void:
	right.count = tick_main.revision


func _deferred_writer() -> void:
	pass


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
