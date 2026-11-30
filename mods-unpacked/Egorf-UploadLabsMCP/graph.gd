extends RefCounted


static func active_windows(tree: SceneTree) -> Node:
	var globals := tree.root.get_node_or_null("Globals")
	if globals == null:
		return null
	var desktop = globals.get("desktop")
	if not is_instance_valid(desktop) or not desktop.is_inside_tree() or not desktop.is_node_ready() or desktop.is_queued_for_deletion():
		return null
	var windows = desktop.get("windows")
	if not is_instance_valid(windows) or windows.is_queued_for_deletion():
		return null
	return windows


static func snapshot(windows: Node) -> Dictionary:
	var nodes := []
	var connections := []
	for window in windows.get_children():
		if window.is_queued_for_deletion():
			continue
		nodes.append(_summary(window))
		for port in _ports(window):
			if not is_instance_valid(port) or port.is_queued_for_deletion():
				continue
			var source := _endpoint(window, port)
			for target in _targets(port, windows):
				connections.append({"from": source, "to": target})
	return {"nodes": nodes, "connections": connections}


static func find_node(windows: Node, node_id: String) -> Dictionary:
	for window in windows.get_children():
		if str(window.get_instance_id()) != node_id or window.is_queued_for_deletion():
			continue
		var result := _summary(window)
		var ports := []
		for port in _ports(window):
			if not is_instance_valid(port) or port.is_queued_for_deletion():
				continue
			var resource = port.get("resource")
			ports.append({
				"id": _port_id(window, port),
				"name": str(port.name),
				"direction": _direction(port),
				"resource": null if resource == "" else resource,
				"source": _neighbor(port.get("input"), windows),
				"targets": _targets(port, windows),
				"count": _metric(port, "count"),
				"production": _metric(port, "production"),
				"required": _metric(port, "required"),
			})
		result["ports"] = ports
		result["paused"] = window.get("paused")
		return result
	return {}


static func _summary(window: Node) -> Dictionary:
	var title := window.get_node_or_null("TitlePanel/TitleContainer/Title") as Label
	var display_name := window.tr(title.text) if title and not title.text.is_empty() else str(window.name)
	var kind = window.get("window")
	if kind == null or kind == "":
		kind = window.scene_file_path.get_file().get_basename().trim_prefix("window_")
	return {"id": str(window.get_instance_id()), "name": display_name, "type": kind}


static func _ports(window: Node) -> Array:
	var ports = window.get("containers")
	return ports if ports is Array else []


static func _port_id(window: Node, port: Node) -> String:
	var id = port.get("id")
	return str(id) if id != null and id != "" else str(window.get_path_to(port))


static func _endpoint(window: Node, port: Node) -> Dictionary:
	return {"node_id": str(window.get_instance_id()), "port_id": _port_id(window, port)}


static func _neighbor(port, windows: Node) -> Variant:
	if not is_instance_valid(port) or port.is_queued_for_deletion():
		return null
	var window: Node = port.get_parent()
	while window != null and window.get_parent() != windows:
		window = window.get_parent()
	if window == null or window.is_queued_for_deletion():
		return null
	return _endpoint(window, port)


static func _targets(port: Node, windows: Node) -> Array:
	var targets := []
	var outputs = port.get("outputs")
	if outputs is Array:
		for output in outputs:
			var target = _neighbor(output, windows)
			if target != null:
				targets.append(target)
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
