extends RefCounted
## Copies plain values at the tick boundary. Never store scene Objects in the returned graph.

const Graph := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/graph.gd")
const NORMAL_US := 4000
const EXTENDED_US := 250000
const MAX_UNITS := 65536
const MAX_SAFE_INT := 9007199254740991
const MAX_SELECTORS := 500
const MAX_RADIUS := 12

var deadline: int
var units_left := MAX_UNITS
var failure := {}
var resources: Dictionary
var process_inputs := {}
var endpoint_indexes := {}
# Endpoints are reused by physical links, upstream inputs and active transfer lists.
# This map is private to one synchronous capture at the stock tick boundary.
var resolved_ports := {}
var detailed := false


static func error(code: String, message: String) -> Dictionary:
	return {"error": {"code": code, "message": message}}


static func scope_of(request: Dictionary) -> Dictionary:
	for key in request:
		if key not in ["protocol", "method", "include_neighbors", "detail", "radius", "categories", "group_ids", "node_ids", "budget"]:
			return error("bad_request", "Unknown capture parameter.")
	var scope := {
		"include_neighbors": request.get("include_neighbors", false),
		"detail": request.get("detail", "detailed"),
		"radius": request.get("radius", 0),
	}
	if not scope.include_neighbors is bool or scope.detail not in ["compact", "detailed"]:
		return error("bad_request", "Expected a boolean include_neighbors and compact or detailed data.")
	var radius = scope.radius
	if not (radius is int or radius is float) or radius < 0 or radius > MAX_RADIUS or radius != int(radius):
		return error("bad_request", "radius must be an integer from 0 to 12.")
	scope.radius = int(radius)
	if scope.radius and not request.has("node_ids"):
		return error("bad_request", "A radius needs at least one node ID.")
	if request.get("budget", "normal") not in ["normal", "extended"]:
		return error("bad_request", "Expected normal or extended capture budget.")
	for field in ["categories", "group_ids", "node_ids"]:
		if not request.has(field):
			continue
		var items = request[field]
		if not items is Array or items.is_empty() or items.size() > MAX_SELECTORS:
			return error("bad_request", "Expected 1 to 500 IDs in " + field + ".")
		var unique := {}
		for item in items:
			if not item is String or item.is_empty():
				return error("bad_request", "Expected nonempty strings in " + field + ".")
			unique[item] = true
		scope[field] = unique.keys()
		scope[field].sort()
	return scope


static func resource_info(data: Node, id: Variant) -> Dictionary:
	if not id is String or id.is_empty():
		return error("bad_request", "Expected a resource ID.")
	if data == null or not data.get("resources") is Dictionary:
		return error("adapter_incompatible", "The game resource registry is unavailable.")
	var entry = data.resources.get(id)
	if entry == null:
		return error("resource_not_found", "The resource ID is absent from the game registry.")
	if not entry is Dictionary:
		return error("adapter_incompatible", "The resource registry entry has an unexpected shape.")
	var result := {"id": id}
	for field in ["name", "description", "type", "print_type", "suffix", "connection"]:
		if not entry.has(field):
			continue
		var value = entry[field]
		if value is int or value is float:
			if is_finite(value):
				result[field] = value
		elif value is String or value is StringName:
			var label := str(value)
			if field in ["name", "description"]:
				label = data.tr(label)
			if label.length() > 4096:
				return error("resource_too_large", "Resource metadata exceeds its size limit.")
			result[field] = label
	return {"result": result}


func in_time() -> bool:
	if not failure.is_empty():
		return false
	if Time.get_ticks_usec() >= deadline:
		failure = error("capture_budget_exceeded", "Narrow the selection or request an extended capture.")
		return false
	return true


func reserve(count: int) -> bool:
	units_left -= count
	if units_left < 0:
		failure = error("snapshot_too_large", "Select fewer nodes, ports or connections.")
		return false
	return in_time()


func capture(windows: Node, scope: Dictionary, budget: String, stamp: Dictionary, frames: Variant, start: int) -> Dictionary:
	deadline = start + (EXTENDED_US if budget == "extended" else NORMAL_US)
	detailed = scope.detail == "detailed"
	var data := windows.get_node_or_null("/root/Data")
	if data == null or not data.get("windows") is Dictionary or not data.get("resources") is Dictionary:
		return error("adapter_incompatible", "Expected Data.windows and Data.resources registries.")
	resources = data.resources
	var entries: Dictionary = data.windows
	var candidates: Array
	if scope.has("node_ids"):
		var neighborhood := _neighborhood(windows, scope.node_ids, scope.radius)
		if neighborhood.has("error"):
			return neighborhood
		candidates = neighborhood.nodes
	else:
		candidates = windows.get_children()
	if not reserve(candidates.size()):
		return failure
	# Category and neighborhood filters are independent of frame geometry.
	var selection := Graph.select_windows(windows, entries, {"categories": scope.categories} if scope.has("categories") else {}, candidates, self)
	if selection.has("error"):
		return selection
	var selected: Dictionary = selection.selected
	var eligible: Array = selected.values()
	var by_id := {}
	if frames == null:
		frames = windows.get_children() if scope.has("node_ids") else candidates
	var visited := 0
	for window: Node in frames:
		visited += 1
		if visited % 32 == 0 and not in_time():
			return failure
		if not window.is_queued_for_deletion() and Graph._is_frame(window):
			by_id[str(window.get_instance_id())] = window

	var requested: Dictionary = {}
	if scope.has("group_ids"):
		var union := {}
		for id in scope.group_ids:
			if not by_id.has(id):
				return Graph._filter_error("group_not_found", "Node Group '%s' is unavailable." % id)
			var members := _member_ids(by_id[id], eligible, selected)
			if not failure.is_empty():
				return failure
			requested[id] = members
			for member_id in members:
				union[member_id] = true
		# Preserve the original window order when selected frames overlap.
		for id in selected.keys():
			if not union.has(id):
				selected.erase(id)
		eligible = selected.values()
	var graph := stamp.duplicate()
	graph.scope = scope
	graph.nodes = []
	graph.connections = []
	graph.groups = []
	var whole_desktop := not (scope.has("group_ids") or scope.has("categories") or scope.has("node_ids"))
	for id in by_id:
		if not in_time():
			return failure
		var frame: Node = by_id[id]
		var members: Array = requested[id] if requested.has(id) else _member_ids(frame, eligible, selected)
		if not failure.is_empty():
			return failure
		if not members.is_empty() or selected.has(id) or requested.has(id) or whole_desktop:
			graph.groups.append({"id": id, "name": Graph._display_name(frame), "members": members})
	var external := {}
	for w in selected.values():
		if not reserve(1):
			return failure
		graph.nodes.append(Graph.read_window(w, windows, entries, selected, scope.include_neighbors,
			detailed, graph.connections, external, self))
	for id in external:
		if not reserve(1):
			return failure
		graph.nodes.append(Graph.node_summary(instance_from_id(int(id)), entries))
	graph.external_node_ids = external.keys()
	if not in_time():
		return failure
	graph.capture_us = Time.get_ticks_usec() - start
	return {"result": graph}


func _member_ids(frame: Node, eligible: Array, selected: Dictionary) -> Array:
	var result := []
	if _script_is(frame, "res://scenes/windows/window_group.gd"):
		var rect: Rect2 = frame.get_rect().grow(20)
		if not reserve(eligible.size()):
			return result
		for i in eligible.size():
			if i % 32 == 0 and not in_time():
				return result
			var node: Node = eligible[i]
			if node != frame and node is Control and node.is_in_group("selectable") and rect.encloses(node.get_rect()):
				result.append(str(node.get_instance_id()))
	else:
		# Modded frames supply their own membership semantics and can repeat members.
		var selection = frame.get_selection()
		if not selection is Array:
			failure = error("adapter_incompatible", "Node Group selection is not an array.")
			return result
		if not reserve(selection.size()):
			return result
		var seen := {}
		var windows := frame.get_parent()
		for i in selection.size():
			if i % 32 == 0 and not in_time():
				return result
			var member = selection[i]
			if typeof(member) == TYPE_OBJECT and is_instance_valid(member) and member is Node and member != frame:
				var id := str(member.get_instance_id())
				if selected.has(id) and not seen.has(id) and member.get_parent() == windows and not member.is_queued_for_deletion():
					seen[id] = true
					result.append(id)
	return result


func _neighborhood(windows: Node, ids: Array, radius: int) -> Dictionary:
	var frontier := []
	var seen := {}
	for id in ids:
		var numeric_id: int = id.to_int() if id.is_valid_int() else 0
		var w = instance_from_id(numeric_id) if numeric_id > 0 and is_instance_id_valid(numeric_id) else null
		if not is_instance_valid(w) or not w is Node or w.get_parent() != windows or w.is_queued_for_deletion():
			return error("node_not_found", "The node no longer belongs to the active desktop.")
		seen[id] = w
		frontier.append(w)
	for distance in radius:
		var following := []
		for w: Node in frontier:
			if not reserve(1):
				return failure
			for p in Graph._ports(w):
				if typeof(p) != TYPE_OBJECT or (is_instance_valid(p) and not p is Node):
					return error("adapter_incompatible", "A port entry is not a scene node.")
				if not is_instance_valid(p) or p.is_queued_for_deletion():
					continue
				var adjacent := Graph._targets(p, windows, self)
				var src = Graph._neighbor(p.get("input"), windows, self)
				if src != null:
					adjacent.append(src)
				for endpoint in adjacent:
					if not seen.has(endpoint.node_id):
						var neighbor = instance_from_id(int(endpoint.node_id))
						seen[endpoint.node_id] = neighbor
						following.append(neighbor)
		frontier = following
		if frontier.is_empty():
			break
	return {"nodes": seen.values()}


static func _script_is(obj: Object, path: String) -> bool:
	if not is_instance_valid(obj):
		return false
	var script: Script = obj.get_script()
	return script != null and script.resource_path.trim_suffix("c") == path


func begin_window(node: Dictionary, window: Node, with_ports: bool) -> bool:
	if str(node.name).length() > 262144:
		failure = error("snapshot_too_large", "A node label exceeds the capture size limit.")
		return false
	if not window.get("containers") is Array:
		if str(window.scene_file_path).begins_with("res://scenes/windows/window_"):
			failure = error("adapter_incompatible", "A game window no longer exposes its ports.")
		else:
			node.adapter_state = "unsupported"
		return false
	if not with_ports:
		return true
	var paused = window.get("paused")
	if paused != null and not paused is bool:
		failure = error("adapter_incompatible", "The window pause state is not a boolean.")
		return false
	node.paused = paused
	process_inputs.clear()
	var settings := {}
	for key in ["ticking", "importing", "closing", "checking_pairs", "mode", "enabled"]:
		var value = window.get(key)
		if value is bool or value is int or (value is String and value.length() <= 256):
			settings[key] = value
	if _script_is(window, "res://scenes/windows/window_constant_manager.gd") or _script_is(window, "res://scenes/windows/window_item_manager.gd"):
		for ratio in ["ratio", "ratio2"]:
			var value = window.get(ratio)
			if value is float and is_finite(value):
				settings[ratio] = value
	var process = window.get("process")
	if process is Node and process.get_parent() == window and _script_is(process, "res://scripts/process.gd") and process.get("resources") is Array and _stock_process_window(window):
		for p in process.resources:
			if is_instance_valid(p):
				process_inputs[p] = true
		if process.get("processing") is bool:
			settings.processing = process.processing
		if process.get("rate") is float and is_finite(process.rate):
			settings.process_rate = process.rate
	node.settings = settings
	var component = window.get("component")
	if _script_is(window, "res://scenes/windows/window_processor.gd") and component is Node and _script_is(component, "res://scripts/component.gd"):
		var current: int = component.level
		if not component.maxed and is_finite(component.cost) and component.cost >= 0:
			var current_speed: float = window.get_speed(current)
			var next_speed: float = window.get_speed(current + 1)
			if is_finite(current_speed) and is_finite(next_speed):
				node.upgrade = {"action": "upgrade_component", "level": current, "next_level": current + 1,
					"max_level": component.max_level, "currency": component.currency, "cost": component.cost,
					"affordable": component.can_upgrade(), "current_base_speed": current_speed,
					"next_base_speed": next_speed, "unit": "Hz", "basis": "processor_base_clock"}
		settings.component_level = current
	return true


static func _stock_process_window(window: Node) -> bool:
	var script: Script = window.get_script()
	while script != null:
		var path := script.resource_path.trim_suffix("c")
		if path == "res://scenes/windows/window_process.gd":
			return true
		if not path.begins_with("res://scenes/windows/window_"):
			return false
		script = script.get_base_script()
	return false


func begin_port(port: Node) -> bool:
	var src = port.get("input")
	var resource = port.get("resource")
	if (not port.get("outputs") is Array or not "input" in port
			or (src != null and typeof(src) != TYPE_OBJECT)
			or (resource != null and not (resource is String or resource is StringName))):
		reject_port()
		return false
	return reserve(1)


func reject_port() -> void:
	failure = error("adapter_incompatible", "A port no longer exposes valid endpoints or a resource ID.")


func has_endpoint(window: Node, port: Node) -> bool:
	if window != null:
		var ports = window.get("containers")
		if ports is Array:
			# Typical game windows have a handful of ports. Index larger modded windows once.
			if ports.size() <= 16:
				if ports.has(port):
					return true
			else:
				if not endpoint_indexes.has(window):
					if not reserve(ports.size()):
						return false
					var index := {}
					for member in ports:
						index[member] = true
					endpoint_indexes[window] = index
				if endpoint_indexes[window].has(port):
					return true
	reject_port()
	return false


func describe_port(result: Dictionary, port: Node, windows: Node) -> void:
	var id = result.resource
	if id != null:
		if not (id is String or id is StringName):
			reject_port()
			return
		result.resource = str(id)
	var entry = resources.get(id) if id != null else null
	var unit: Variant = null
	var rate_unit: Variant = null
	if entry is Dictionary:
		var suffix = entry.get("suffix", "")
		unit = str(id) if suffix == "" else str(suffix)
		if entry.get("type") in [0, 3, 6]:
			rate_unit = str(unit) + "/s"
	result.metrics = {}
	for key in ["count", "production", "required"]:
		var measurement := {"state": "observed", "unit": rate_unit if key == "production" else unit}
		if key == "count":
			measurement.kind = "unknown"
			if entry is Dictionary and (_script_is(port, "res://scenes/resource_container.gd") or process_inputs.has(port)):
				if entry.get("type") in [0, 3, 6]:
					measurement.kind = "stock"
				elif entry.get("type") in [1, 2, 4, 7]:
					measurement.kind = "gauge"
		if result[key] == null:
			if not key in port:
				measurement.state = "unsupported"
			elif port.get(key) is float and not is_finite(port.get(key)):
				measurement.state = "non_finite"
			else:
				measurement.state = "unavailable"
		elif result[key] is int and (result[key] > MAX_SAFE_INT or result[key] < -MAX_SAFE_INT):
			measurement.state = "exact_integer"
			measurement.exact = str(result[key])
			result[key] = null
		result.metrics[key] = measurement
	if port in process_inputs:
		result.role = "process_input"
	if port.get("transfer") is Array:
		var eligible: Array = port.transfer
		if not reserve(eligible.size()):
			return
		var endpoints := []
		for other in eligible:
			var endpoint = Graph._neighbor(other, windows, self)
			if endpoint != null:
				endpoints.append(endpoint)
		result.active_targets = endpoints
