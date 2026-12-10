extends RefCounted
## Upload Labs 3.0.16 emits the simulation tick synchronously from Main/SecTimer.timeout.
## Connect to that timer after its stock callback, independently of window connection order.

signal post_tick

const Graph := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/graph.gd")
const VERSION := "3.0.16"

var session_id := Crypto.new().generate_random_bytes(16).hex_encode()
var desktop_id := ""
var generation := 0
var desktop_instance := 0
var windows_instance := 0
var tick := 0
var timer: Timer
var tick_source: Node
var tree: SceneTree
var reboot_desktop := -1
var indexed_windows: Node
var candidates := {}
var pending_index := []
var index_offset := 0


func clear() -> void:
	if is_instance_valid(timer) and timer.timeout.is_connected(_completed):
		timer.timeout.disconnect(_completed)
	timer = null
	if is_instance_valid(tick_source):
		_unbind_context()
	tick_source = null
	reboot_desktop = -1
	tree = null
	session_id = Crypto.new().generate_random_bytes(16).hex_encode()
	desktop_instance = 0
	windows_instance = 0
	desktop_id = ""
	tick = 0
	_bind_windows(null)


func sync(scene: SceneTree) -> void:
	tree = scene
	var windows := Graph.active_windows(tree)
	var globals: Node = tree.root.get_node_or_null("Globals")
	var new_desktop: int = globals.desktop.get_instance_id() if windows != null else 0
	var new_windows: int = windows.get_instance_id() if windows != null else 0
	if new_desktop != desktop_instance or new_windows != windows_instance:
		generation += 1
		desktop_instance = new_desktop
		windows_instance = new_windows
		desktop_id = str(generation) if windows != null else ""
		_bind_windows(windows)
	var main: Node = tree.root.get_node_or_null("Main")
	var current: Timer = main.get_node_or_null("SecTimer") as Timer if main != null else null
	if is_instance_valid(timer) and timer != current and timer.timeout.is_connected(_completed):
		timer.timeout.disconnect(_completed)
	timer = current
	var signals := tree.root.get_node_or_null("Signals")
	if tick_source != signals:
		if is_instance_valid(tick_source):
			_unbind_context()
		tick_source = signals
		if is_instance_valid(tick_source):
			if tick_source.has_signal("reboot"):
				tick_source.connect("reboot", _on_reboot)
			if tick_source.has_signal("desktop_ready"):
				tick_source.connect("desktop_ready", _on_desktop_ready)
	if is_instance_valid(timer) and not timer.timeout.is_connected(_completed) and _stock_timer(main):
		timer.timeout.connect(_completed)


func _bind_windows(windows: Node) -> void:
	if is_instance_valid(indexed_windows):
		indexed_windows.child_entered_tree.disconnect(_index_node)
		indexed_windows.child_exiting_tree.disconnect(_forget_node)
	candidates.clear()
	index_offset = 0
	indexed_windows = windows
	if windows == null:
		pending_index = []
	else:
		pending_index = windows.get_children()
		windows.child_entered_tree.connect(_index_node)
		windows.child_exiting_tree.connect(_forget_node)


func _index_node(window: Node) -> void:
	if not window.has_method("get_selection"):
		return
	var script: Script = window.get_script()
	if Graph._is_frame(window) or script == null or not script.resource_path.begins_with("res://scenes/windows/"):
		# A modded selection implementation may change its type at runtime.
		candidates[window.get_instance_id()] = window


func _forget_node(window: Node) -> void:
	candidates.erase(window.get_instance_id())


func advance_index() -> void:
	if pending_index.is_empty():
		return
	var deadline := Time.get_ticks_usec() + 350
	while index_offset < pending_index.size():
		var window = pending_index[index_offset]
		index_offset += 1
		if is_instance_valid(window) and window.get_parent() == indexed_windows:
			_index_node(window)
		if Time.get_ticks_usec() >= deadline:
			return
	pending_index = []


func frames() -> Variant:
	return candidates.values() if pending_index.is_empty() else null


func _unbind_context() -> void:
	if tick_source.has_signal("reboot") and tick_source.is_connected("reboot", _on_reboot):
		tick_source.disconnect("reboot", _on_reboot)
	if tick_source.has_signal("desktop_ready") and tick_source.is_connected("desktop_ready", _on_desktop_ready):
		tick_source.disconnect("desktop_ready", _on_desktop_ready)


func _on_reboot() -> void:
	var windows := Graph.active_windows(tree)
	reboot_desktop = tree.root.get_node("Globals").desktop.get_instance_id() if windows != null else 0
	generation += 1
	desktop_id = str(generation)


func _on_desktop_ready() -> void:
	reboot_desktop = -1


func _stock_timer(main: Node) -> bool:
	if not is_instance_valid(main) or not main.has_method("_on_sec_timer_timeout"):
		return false
	var script: Script = main.get_script()
	if script == null or script.resource_path.trim_suffix("c") != "res://main.gd":
		return false
	if timer.process_callback != Timer.TIMER_PROCESS_PHYSICS or not is_equal_approx(timer.wait_time, 0.05):
		return false
	var expected := Callable(main, "_on_sec_timer_timeout")
	var found := false
	for connection in timer.timeout.get_connections():
		if connection.callable == expected and not int(connection.flags) & Object.CONNECT_DEFERRED:
			found = true
		elif connection.callable != _completed or not found:
			return false
	return found


func issue(wait_for_reboot := true) -> Dictionary:
	if tree == null:
		return {"code": "scene_loading", "message": "The game scene is loading."}
	var globals: Node = tree.root.get_node_or_null("Globals")
	if globals != null and not "desktop" in globals:
		return {"code": "adapter_incompatible", "message": "Globals no longer exposes the active desktop."}
	if globals != null:
		var current = globals.get("desktop")
		if current != null and (typeof(current) != TYPE_OBJECT or (is_instance_valid(current) and (not current is Node or not "windows" in current))):
			return {"code": "adapter_incompatible", "message": "The active desktop no longer exposes windows."}
		if is_instance_valid(current) and current is Node:
			var windows = current.get("windows")
			if windows != null and (typeof(windows) != TYPE_OBJECT or (is_instance_valid(windows) and not windows is Node)):
				return {"code": "adapter_incompatible", "message": "The windows container is not a node."}
	if desktop_id == "" or (wait_for_reboot and reboot_desktop >= 0):
		return {"code": "scene_loading", "message": "The desktop is not ready."}
	var data := tree.root.get_node_or_null("Data")
	if data == null or not data.get("windows") is Dictionary or not data.get("resources") is Dictionary:
		return {"code": "adapter_incompatible", "message": "The game registries do not match the capture adapter."}
	var actual := str(ProjectSettings.get_setting("application/config/version", ""))
	if actual != VERSION:
		return {"code": "adapter_incompatible", "message": "Strict capture expected Upload Labs %s, found %s. Try list_groups, get_graph or get_node for live reads." % [VERSION, actual]}
	if not is_instance_valid(timer) or not _stock_timer(timer.get_parent()) or not timer.timeout.is_connected(_completed):
		return {"code": "consistency_unavailable", "message": "The stock post-tick callback is unavailable."}
	if not is_instance_valid(tick_source) or not tick_source.has_signal("tick"):
		return {"code": "consistency_unavailable", "message": "The game tick signal is unavailable."}
	if timer.is_stopped() or timer.paused or not timer.can_process():
		return {"code": "consistency_unavailable", "message": "The simulation timer is stopped. Resume the desktop."}
	return {}


func post_tick_issue(wait_for_reboot := true) -> Dictionary:
	var problem := issue(wait_for_reboot)
	if not problem.is_empty():
		return problem
	return listener_issue(Signal(tick_source, "tick"))


static func listener_issue(tick_signal: Signal) -> Dictionary:
	# Godot explicitly supports concurrent signal operations. No scene values
	# or connected callables are read or invoked on a worker.
	if tick_signal.is_null():
		return {"code": "consistency_unavailable", "message": "The simulation tick signal disappeared."}
	for connection in tick_signal.get_connections():
		if int(connection.flags) & Object.CONNECT_DEFERRED:
			return {"code": "consistency_unavailable", "message": "A deferred tick listener prevents a verified post-tick capture."}
	return {}


func _completed() -> void:
	# A reboot on the same desktop requires desktop_ready. A replacement can
	# complete its first verified tick even if the old scene skipped that signal.
	if reboot_desktop >= 0 and desktop_instance != 0 and desktop_instance != reboot_desktop:
		var generation_before := generation
		var timer_before := timer
		sync(tree)
		if generation == generation_before and timer == timer_before and post_tick_issue(false).is_empty():
			reboot_desktop = -1
	tick += 1
	post_tick.emit()


func stamp() -> Dictionary:
	var result := {"schema_version": 1, "session_id": session_id, "desktop_id": desktop_id,
		"tick": tick, "phase": "post_tick", "monotonic_ms": Time.get_ticks_msec(),
		"captured_at": Time.get_datetime_string_from_system(true) + "Z",
		"game_version": str(ProjectSettings.get_setting("application/config/version", ""))}
	var globals: Node = tree.root.get_node_or_null("Globals")
	var stats = globals.get("stats")
	if stats is Dictionary and (stats.get("elapsed_time") is float or stats.get("elapsed_time") is int) and is_finite(stats.elapsed_time):
		result.sim_time = stats.elapsed_time
	var attributes := tree.root.get_node_or_null("Attributes")
	if attributes != null and (attributes.get("tick_speed") is float or attributes.get("tick_speed") is int):
		var multiplier: float = attributes.tick_speed / 0.05 * Engine.time_scale
		if is_finite(multiplier):
			result.time_multiplier = multiplier
	return result
