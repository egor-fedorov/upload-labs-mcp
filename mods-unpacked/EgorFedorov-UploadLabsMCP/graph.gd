extends RefCounted


static func active_windows(tree: SceneTree) -> Node:
	var globals := tree.root.get_node_or_null("Globals")
	if globals == null:
		return null
	var desktop = globals.get("desktop")
	if typeof(desktop) != TYPE_OBJECT or not is_instance_valid(desktop) or not desktop is Node or not desktop.is_inside_tree() or not desktop.is_node_ready() or desktop.is_queued_for_deletion():
		return null
	var windows = desktop.get("windows")
	if typeof(windows) != TYPE_OBJECT or not is_instance_valid(windows) or not windows is Node or windows.is_queued_for_deletion():
		return null
	return windows


static func registry(windows: Node) -> Dictionary:
	var data := windows.get_node_or_null("/root/Data")
	var entries = data.get("windows") if data != null else null
	return entries if entries is Dictionary else {}


static func _category(entry: Variant) -> String:
	if entry is Dictionary:
		var value = entry.get("category")
		if (value is String or value is StringName) and not str(value).is_empty():
			return str(value)
	return "uncategorized"


static func _category_counts(entries: Dictionary) -> Dictionary:
	var counts := {"uncategorized": 0}
	for entry in entries.values():
		counts[_category(entry)] = 0
	return counts


static func _is_frame(window: Node) -> bool:
	return window.get("window") == "group" and window.has_method("get_selection")


static func list_groups(windows: Node, entries: Dictionary) -> Dictionary:
	var counts := _category_counts(entries)
	var frames := []
	for window in windows.get_children():
		if window.is_queued_for_deletion():
			continue
		var category := _category(entries.get(_window_type(window)))
		counts[category] += 1
		if _is_frame(window):
			frames.append({"id": str(window.get_instance_id()), "name": _display_name(window)})
	var categories := []
	var ids := counts.keys()
	ids.sort()
	for id in ids:
		categories.append({"id": id, "node_count": counts[id]})
	return {"categories": categories, "node_groups": frames}


static func _filter_error(code: String, message: String) -> Dictionary:
	return {"error": {"code": code, "message": message + " Use list_groups() for available IDs."}}


static func filtered_graph(windows: Node, entries: Dictionary, request: Dictionary, include_ports := false) -> Dictionary:
	var neighbors = request.get("include_neighbors", false)
	if not neighbors is bool or not (request.has("categories") or request.has("group_ids")):
		return _filter_error("bad_request", "Expected a graph selector and a boolean include_neighbors.")
	var selection := select_windows(windows, entries, request)
	if selection.has("error"):
		return selection
	return {"result": snapshot(windows, entries, selection.selected, neighbors, include_ports)}


static func select_windows(windows: Node, entries: Dictionary, request: Dictionary, candidates: Variant = null, capture = null) -> Dictionary:
	for key in ["categories", "group_ids"]:
		if not request.has(key):
			continue
		var values = request[key]
		if not values is Array or values.is_empty():
			return _filter_error("bad_request", "%s must be a nonempty array." % key)
		for value in values:
			if not value is String or value.is_empty():
				return _filter_error("bad_request", "%s must contain nonempty strings." % key)

	var categories: Array = request.get("categories", [])
	var unchecked := {}
	for category in categories:
		unchecked[category] = true
	# A matching desktop window proves its category exists. A category without a
	# live member still needs checking against the game's complete type registry.
	if not unchecked.is_empty() and request.has("group_ids"):
		var problem := _verify_categories(unchecked, entries)
		if problem:
			return problem
		unchecked.clear()

	var members := {}
	var group_ids: Array = request.get("group_ids", [])
	if not group_ids.is_empty():
		var frames := {}
		for window in windows.get_children():
			if not window.is_queued_for_deletion() and _is_frame(window):
				frames[str(window.get_instance_id())] = window
		for id in group_ids:
			if not frames.has(id):
				return _filter_error("group_not_found", "Node Group '%s' is unavailable." % id)
			var frame: Node = frames[id]
			for member in frame.get_selection():
				# The game selects the frame itself when moving it with its contents.
				if member != frame:
					members[member] = true

	var selected := {}
	var category_by_type := {}
	var visited := 0
	for window in (windows.get_children() if candidates == null else candidates):
		if capture != null:
			visited += 1
			if visited % 32 == 0 and not capture.in_time():
				return capture.failure
		if window.is_queued_for_deletion() or (not group_ids.is_empty() and not members.has(window)):
			continue
		if not categories.is_empty():
			var kind := _window_type(window)
			if not category_by_type.has(kind):
				category_by_type[kind] = _category(entries.get(kind))
			var category: String = category_by_type[kind]
			if category not in categories:
				continue
			unchecked.erase(category)
		selected[str(window.get_instance_id())] = window
	if not unchecked.is_empty():
		var problem := _verify_categories(unchecked, entries)
		if problem:
			return problem
	return {"selected": selected}


static func _verify_categories(requested: Dictionary, entries: Dictionary) -> Dictionary:
	var known := _category_counts(entries)
	for category in requested:
		if not known.has(category):
			return _filter_error("unknown_category", "Unknown category '%s'." % category)
	return {}


static func snapshot(windows: Node, entries: Dictionary, selection: Variant = null, include_neighbors := false, include_ports := false) -> Dictionary:
	var nodes := []
	var connections := []
	var external := {}
	var candidates: Array = windows.get_children() if selection == null else selection.values()
	for window in candidates:
		if window.is_queued_for_deletion():
			continue
		nodes.append(read_window(window, windows, entries, selection, include_neighbors, include_ports,
			connections, external))
	for id in external:
		nodes.append(node_summary(instance_from_id(int(id)), entries))
	var result := {"nodes": nodes, "connections": connections}
	if include_neighbors:
		result["external_node_ids"] = external.keys()
	return result


static func read_window(window: Node, windows: Node, entries: Dictionary, selection: Variant,
		include_neighbors: bool, include_ports: bool, connections: Array, external: Dictionary, capture = null) -> Dictionary:
	var node := node_summary(window, entries)
	if capture != null and not capture.begin_window(node, window, include_ports):
		return node
	if include_ports:
		if capture == null:
			node["paused"] = window.get("paused")
		node["ports"] = []
	for port in _ports(window):
		if typeof(port) != TYPE_OBJECT or (is_instance_valid(port) and not port is Node):
			if capture != null:
				capture.reject_port()
			continue
		if not is_instance_valid(port) or port.is_queued_for_deletion():
			continue
		if capture != null:
			if not window.is_ancestor_of(port):
				capture.reject_port()
				return node
			if not capture.begin_port(port):
				return node
		var endpoint := _endpoint(window, port)
		var targets := _targets(port, windows, capture)
		var source = _neighbor(port.get("input"), windows, capture) if include_neighbors or include_ports or capture != null else null
		if include_ports:
			var detail := _port_details(port, endpoint.port_id, source, targets)
			if capture != null:
				capture.describe_port(detail, port, windows)
			node.ports.append(detail)
		for target in targets:
			if selection != null and not selection.has(target.node_id):
				if not include_neighbors:
					continue
				external[target.node_id] = true
			connections.append({"from": endpoint, "to": target})
		# Selected sources are covered by their outgoing connections.
		if include_neighbors and source != null and not selection.has(source.node_id):
			external[source.node_id] = true
			connections.append({"from": source, "to": endpoint})
	return node


static func find_node(windows: Node, node_id: String) -> Dictionary:
	for window in windows.get_children():
		if str(window.get_instance_id()) != node_id or window.is_queued_for_deletion():
			continue
		var result := node_summary(window, registry(windows))
		var ports := []
		for port in _ports(window):
			if not is_instance_valid(port) or port.is_queued_for_deletion():
				continue
			ports.append(_port_details(port, _port_id(window, port),
				_neighbor(port.get("input"), windows), _targets(port, windows)))
		result["ports"] = ports
		result["paused"] = window.get("paused")
		return result
	return {}


static func _display_name(window: Node) -> String:
	if _is_frame(window):
		var custom = window.get("custom_name")
		if custom is String and not custom.is_empty():
			return custom
	var title := window.get_node_or_null("TitlePanel/TitleContainer/Title") as Label
	return window.tr(title.text) if title and not title.text.is_empty() else str(window.name)


static func _window_type(window: Node) -> String:
	var kind = window.get("window")
	if kind == null or kind == "":
		return window.scene_file_path.get_file().get_basename().trim_prefix("window_")
	return str(kind)


static func node_summary(window: Node, entries: Dictionary) -> Dictionary:
	var kind := _window_type(window)
	return {"id": str(window.get_instance_id()), "name": _display_name(window),
		"type": kind, "category": _category(entries.get(kind))}


static func _ports(window: Node) -> Array:
	var ports = window.get("containers")
	return ports if ports is Array else []


static func _port_details(port: Node, port_id: String, source: Variant, targets: Array) -> Dictionary:
	var resource = port.get("resource")
	return {
		"id": port_id,
		"name": str(port.name),
		"direction": _direction(port),
		"resource": null if resource == "" else resource,
		"source": source,
		"targets": targets,
		"count": _metric(port, "count"),
		"production": _metric(port, "production"),
		"required": _metric(port, "required"),
	}


static func _port_id(window: Node, port: Node) -> String:
	var id = port.get("id")
	return str(id) if id != null and id != "" else str(window.get_path_to(port))


static func _endpoint(window: Node, port: Node) -> Dictionary:
	return {"node_id": str(window.get_instance_id()), "port_id": _port_id(window, port)}


static func _neighbor(port, windows: Node, capture = null) -> Variant:
	if port == null:
		return null
	if typeof(port) != TYPE_OBJECT or (is_instance_valid(port) and not port is Node):
		if capture != null:
			capture.reject_port()
		return null
	if not is_instance_valid(port) or port.is_queued_for_deletion():
		return null
	if capture != null and capture.resolved_ports.has(port):
		return capture.resolved_ports[port]
	var window: Node = port.get_parent()
	while window != null and window.get_parent() != windows:
		if window.is_queued_for_deletion():
			return null
		window = window.get_parent()
	if window != null and window.is_queued_for_deletion():
		return null
	if capture != null and not capture.has_endpoint(window, port):
		return null
	if window == null:
		return null
	var point := _endpoint(window, port)
	if capture != null:
		capture.resolved_ports[port] = point
	return point


static func _targets(port: Node, windows: Node, capture = null) -> Array:
	var targets := []
	var outputs = port.get("outputs")
	if outputs is Array:
		if capture != null and not capture.reserve(outputs.size()):
			return targets
		var traversed := 0
		for output in outputs:
			var target = _neighbor(output, windows, capture)
			if target != null:
				targets.append(target)
			if capture != null:
				traversed += 1
				if traversed % 32 == 0 and not capture.in_time():
					break
	return targets


static func _direction(port: Node) -> String:
	var input := port.is_in_group("input") or port.has_node("InputConnector")
	var output := port.is_in_group("output") or port.has_node("OutputConnector")
	if input and output:
		return "bidirectional"
	if input:
		return "input"
	if output:
		return "output"
	return "internal"


static func _metric(port: Node, key: String) -> Variant:
	var value = port.get(key)
	if value is int or (value is float and is_finite(value)):
		return value
	return null
