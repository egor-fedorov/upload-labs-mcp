extends RefCounted
## A cursor freezes membership. Only the current window's records and the last
## response are buffered, so a large fan-out can cross page boundaries.

const Graph := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/graph.gd")
const PAGE_BYTES := 16 * 1024
const SLICE_USEC := 1500
const IDLE_MS := 120000
const MAX_SCANS := 32

class Scan:
	var key := Crypto.new().generate_random_bytes(16).hex_encode()
	var desktop_id: int
	var selected: Dictionary
	var ids: Array
	var index := 0
	var pending: Array = []
	var offset := 0
	var seen_external := {}
	var ports: bool
	var neighbors: bool
	var page_number := 0
	var last_cursor := ""
	var next_cursor: Variant
	var last_page := {}
	var touched: int

	func _init(windows: Node, selection: Dictionary, request: Dictionary) -> void:
		desktop_id = windows.get_instance_id()
		selected = selection
		ids = selection.keys()
		ports = request.get("include_ports", false)
		neighbors = request.get("include_neighbors", false)

	func visit(window: Node, windows: Node, entries: Dictionary) -> void:
		var edges := []
		var external := {}
		var node := Graph.read_window(window, windows, entries, selected, neighbors, ports, edges, external)
		var details: Array = node.get("ports", [])
		node.erase("ports")
		node["kind"] = "node"
		pending = [node]
		offset = 0
		for port in details:
			var targets: Array = port.targets
			port.erase("targets")
			port["kind"] = "port"
			port["node_id"] = node.id
			pending.append(port)
			# Internal and expanded targets are already represented by connection records.
			if not neighbors:
				for target in targets:
					if not selected.has(target.node_id):
						pending.append({"kind": "port_target", "from": {"node_id": node.id, "port_id": port.id}, "to": target})
		for edge in edges:
			edge["kind"] = "connection"
			pending.append(edge)
		for id in external:
			if not seen_external.has(id):
				seen_external[id] = true
				var neighbor := Graph.node_summary(instance_from_id(int(id)), entries)
				neighbor["kind"] = "external_node"
				pending.append(neighbor)

	func finished() -> bool:
		return index == ids.size() and offset == pending.size()

	func release_selection() -> void:
		selected.clear()
		ids.clear()
		seen_external.clear()
		pending.clear()

var scans := {}
var next_sweep := 0
var desktop_id := 0
var generation := -1


func discard(prefix: String) -> void:
	scans.erase(prefix)


func clear() -> void:
	scans.clear()


func maintain(tree: SceneTree, now: int, current_generation: int) -> void:
	if generation != current_generation:
		clear()
		generation = current_generation
	if scans.is_empty():
		return
	var windows := Graph.active_windows(tree)
	if windows == null or windows.get_instance_id() != desktop_id:
		clear()
	else:
		expire_idle(now)


func expire_idle(now: int) -> void:
	if scans.is_empty() or now < next_sweep:
		return
	next_sweep = now + 1000
	for key in scans.keys():
		var scan: Scan = scans[key]
		if now - scan.touched >= IDLE_MS or not is_instance_id_valid(scan.desktop_id):
			scans.erase(key)


func _error(code: String, message: String) -> Dictionary:
	return {"error": {"code": code, "message": message}}


func page(windows: Node, request: Dictionary) -> Dictionary:
	var now := Time.get_ticks_msec()
	var deadline := Time.get_ticks_usec() + SLICE_USEC
	expire_idle(now)
	var scan: Scan
	var cursor = request.get("cursor", "")
	if request.has("cursor"):
		if not cursor is String or cursor.is_empty():
			return _error("bad_request", "Expected a nonempty cursor from get_graph_page.")
		for key in ["categories", "group_ids", "include_ports", "include_neighbors"]:
			if request.has(key):
				return _error("bad_request", "Pass only the cursor when continuing a graph page.")
		scan = scans.get(cursor.get_slice(".", 0))
		if scan == null or windows == null or windows.get_instance_id() != scan.desktop_id or now - scan.touched >= IDLE_MS:
			return _error("cursor_expired", "Start a new graph traversal without a cursor.")
		if cursor == scan.last_cursor:
			scan.touched = now
			return {"result": scan.last_page}
		if cursor != scan.next_cursor:
			return _error("cursor_expired", "Start a new graph traversal without a cursor.")
	else:
		if windows == null:
			return _error("scene_loading", "The game desktop is not ready yet.")
		if not request.get("include_ports", false) is bool or not request.get("include_neighbors", false) is bool:
			return _error("bad_request", "Expected boolean graph page options.")
		if windows.get_instance_id() != desktop_id:
			clear()
			desktop_id = windows.get_instance_id()
		var selection := Graph.select_windows(windows, Graph.registry(windows), request)
		if selection.has("error"):
			return selection
		scan = Scan.new(windows, selection.selected, request)

	scan.page_number += 1
	var next := "%s.%d" % [scan.key, scan.page_number]
	var records := []
	var result := {"records": records, "next_cursor": next}
	# Allow for the MCP envelope and both structuredContent and its compact text mirror.
	var used := 256 + _wire_cost(result)
	var entries := Graph.registry(windows)
	while not scan.finished():
		if scan.offset == scan.pending.size():
			var id: String = scan.ids[scan.index]
			scan.index += 1
			var window = instance_from_id(int(id))
			if is_instance_valid(window) and window.get_parent() == windows and not window.is_queued_for_deletion():
				scan.visit(window, windows, entries)
		if scan.offset < scan.pending.size():
			var record = scan.pending[scan.offset]
			var needed := _wire_cost(record) + (0 if records.is_empty() else 2)
			if used + needed > PAGE_BYTES:
				if records.is_empty():
					scans.erase(scan.key)
					return _error("record_too_large", "A single graph record exceeds 16 KiB. Narrow the selection or shorten the node name.")
				break
			records.append(record)
			used += needed
			scan.offset += 1
		if Time.get_ticks_usec() >= deadline:
			break

	if scan.finished():
		result.next_cursor = null
		scan.release_selection()
	elif cursor.is_empty():
		if scans.size() >= MAX_SCANS:
			return _error("page_busy", "Too many recent graph traversals. Resume an existing cursor or retry after two minutes.")
		scans[scan.key] = scan
	scan.touched = now
	scan.last_cursor = cursor
	scan.next_cursor = result.next_cursor
	scan.last_page = result
	return {"result": result}


func _wire_cost(value: Dictionary) -> int:
	var encoded := JSON.stringify(value, "", false, true)
	return 2 * encoded.to_utf8_buffer().size() + encoded.count('"') + encoded.count("\\")
