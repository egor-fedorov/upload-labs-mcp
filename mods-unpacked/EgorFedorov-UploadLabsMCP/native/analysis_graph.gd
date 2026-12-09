extends RefCounted
## Queries over the immutable directed port graph. All traversal limits apply to work.

const Index := preload("graph_index.gd")
const Values := preload("analysis_values.gd")
const CaseFold := preload("analysis_casefold.gd")


static func _result(mode: String, records: Array, reasons: Dictionary = {}, extra: Dictionary = {}) -> Dictionary:
	return {"result": {
		"mode": mode, "records": records, "complete": reasons.is_empty(), "limits_hit": Index.sorted_keys(reasons),
	}.merged(extra)}


static func _summary(node: Dictionary) -> Dictionary:
	return Values.fields(node, ["id", "name", "type", "category", "paused"])


static func _require_node(idx: Index, key: Variant) -> Dictionary:
	if not key:
		return Values.failure("bad_request", "Expected a node ID from this snapshot.")
	if not idx.nodes.has(key):
		return Values.failure("node_not_found", "Node '%s' is outside this snapshot." % key)
	return {}


static func _search(idx: Index, args: Dictionary, node_limit: int) -> Dictionary:
	var records := []
	var reasons := {}
	var text: String = CaseFold.fold(args.text) if args.get("text") else ""
	for key in Index.sorted_keys(idx.nodes):
		var node: Dictionary = idx.nodes[key]
		if not text.is_empty():
			var found := false
			for field in ["id", "name", "type"]:
				if text in CaseFold.fold(str(node.get(field, ""))):
					found = true
					break
			if not found:
				continue
		if args.get("node_type") and node.get("type") != args.node_type:
			continue
		if args.get("category") and node.get("category") != args.category:
			continue
		if args.get("resource"):
			if not idx.detailed_nodes.has(key):
				reasons["ports_not_captured"] = true
				continue
			if not idx.resources[key].has(args.resource):
				continue
		if records.size() == node_limit:
			reasons["max_nodes"] = true
			break
		records.append(_summary(node).merged({"kind": "node", "external": idx.external.has(key)}))
	return _result("search", records, reasons)


static func _details(idx: Index, ids: Variant, node_limit: int, edge_limit: int) -> Dictionary:
	if not ids is Array or ids.is_empty():
		return Values.failure("bad_request", "Pass a nonempty list of node_ids.")
	var unique := Index.as_set(ids)
	for key in unique:
		var issue := _require_node(idx, key)
		if issue:
			return issue
	var records := []
	var reasons := {}
	if unique.size() > node_limit:
		reasons["max_nodes"] = true
	var edges_used := 0
	for key in unique.keys().slice(0, node_limit):
		var node: Dictionary = idx.nodes[key]
		var row := node.duplicate()
		row.erase("ports")
		row.merge({"kind": "node", "external": idx.external.has(key), "ports_captured": idx.detailed_nodes.has(key)}, true)
		records.append(row)
		if not node.get("ports") is Array:
			continue
		for port in node.ports:
			var port_row: Dictionary = port.duplicate()
			port_row.erase("targets")
			port_row.erase("active_targets")
			var eligible: bool = port.has("active_targets")
			port_row.merge({"kind": "port", "node_id": key, "active_targets_known": eligible}, true)
			records.append(port_row)
			var active: Dictionary = idx.active_targets.get([key, port.id], {})
			for target in port.get("targets", []):
				if edges_used == edge_limit:
					reasons["max_edges"] = true
					break
				records.append({
					"kind": "port_target", "from": {"node_id": key, "port_id": port.id}, "to": target,
					"active": active.has(Index.endpoint(target)) if eligible else null,
				})
				edges_used += 1
	return _result("nodes", records, reasons)


static func _resource_bucket(totals: Dictionary, resource: String) -> Dictionary:
	if not totals.has(resource):
		totals[resource] = {
			"kind": "resource", "resource": resource, "ports": 0, "input_ports": 0,
			"output_ports": 0, "incoming_connections": 0, "internal_connections": 0, "outgoing_connections": 0,
		}
	return totals[resource]


static func _resources(idx: Index, resource: Variant, node_limit: int, edge_limit: int) -> Dictionary:
	if resource != null and resource == "":
		return Values.failure("bad_request", "Expected a nonempty resource ID.")
	var totals := {}
	var connections := []
	var nodes := Index.as_set(Index.sorted_keys(idx.members).slice(0, node_limit))
	var reasons := {}
	if nodes.size() < idx.members.size():
		reasons["max_nodes"] = true
	if not idx.boundary_known:
		reasons["boundary_not_captured"] = true
	for key in nodes:
		if not idx.detailed_nodes.has(key):
			reasons["ports_not_captured"] = true
			continue
		for port in idx.nodes[key].ports:
			var label = port.resource
			if not label:
				reasons["unknown_resource"] = true
				continue
			if resource != null and resource != label:
				continue
			var bucket := _resource_bucket(totals, label)
			bucket.ports += 1
			match port.direction:
				"input":
					bucket.input_ports += 1
				"output":
					bucket.output_ports += 1
				"bidirectional":
					bucket.input_ports += 1
					bucket.output_ports += 1
				"internal":
					pass
				_:
					reasons["unknown_port_direction"] = true
	var examined := mini(edge_limit, idx.physical_edges.size())
	if examined < idx.physical_edges.size():
		reasons["max_edges"] = true
	var unclassified := 0
	for i in examined:
		var edge: Array = idx.physical_edges[i]
		var source: Array = edge[0]
		var target: Array = edge[1]
		var source_inside := idx.members.has(source[0])
		var target_inside := idx.members.has(target[0])
		if not source_inside and not target_inside:
			continue
		if (source_inside and not nodes.has(source[0])) or (target_inside and not nodes.has(target[0])):
			continue
		var left = idx.ports.get(source, {}).get("resource")
		var right = idx.ports.get(target, {}).get("resource")
		var label = left if left else right
		if not label or (left and right and left != right):
			reasons["resource_conflict" if label else "unknown_resource"] = true
			unclassified += 1
			continue
		if resource != null and resource != label:
			continue
		var direction := "internal"
		if not source_inside:
			direction = "incoming"
		elif not target_inside:
			direction = "outgoing"
		var bucket := _resource_bucket(totals, label)
		bucket[direction + "_connections"] += 1
		if resource != null:
			var active = idx.active_targets.get(source)
			connections.append({
				"kind": "connection", "resource": label, "direction": direction,
				"from": idx.named_endpoint(source), "to": idx.named_endpoint(target),
				"resource_basis": "both" if left and right else ("source" if left else "target"),
				"transfer_eligible": active.has(target) if active != null else null,
			})
	var records := []
	for label in Index.sorted_keys(totals):
		records.append(totals[label])
	records.append_array(connections)
	return _result("resources", records, reasons, {
		"examined_nodes": nodes.size(), "examined_edges": examined, "unclassified_connections": unclassified,
	})


static func _walk(idx: Index, args: Dictionary, mode: String, depth_limit: int, node_limit: int, edge_limit: int) -> Dictionary:
	var start = args.get("node_id")
	var issue := _require_node(idx, start)
	if issue:
		return issue
	var destination = args.get("target_id") if mode == "path" else null
	if mode == "path":
		if idx.scoped and destination and not idx.nodes.has(destination):
			if not idx.outgoing.has(destination) and not idx.incoming.has(destination):
				return _result(mode, [{"kind": "frontier", "node_id": destination, "reason": "target_outside_capture"}],
					{"selection_boundary": true}, {"found": null, "examined_edges": 0})
		else:
			issue = _require_node(idx, destination)
			if issue:
				return issue

	var reverse: bool = args.get("direction", "upstream") == "upstream"
	var neighbors: Dictionary = idx.incoming if reverse else idx.outgoing
	var resource = args.get("resource")
	var queue := [[start, 0]]
	var head := 0
	var parent := {}
	parent[start] = null
	var records := []
	var reasons := {}
	var examined := 0
	while head < queue.size() and not parent.has(destination):
		var current = queue[head][0]
		var depth: int = queue[head][1]
		head += 1
		var options: Array = neighbors.get(current, [])
		if not idx.members.has(current) or (not idx.boundary_known and not idx.detailed_nodes.has(current)):
			reasons["selection_boundary"] = true
			records.append({"kind": "frontier", "node_id": current, "reason": "uncaptured_neighbors"})
		if depth == depth_limit:
			if options:
				reasons["max_depth"] = true
			continue
		for edge in options:
			if examined >= edge_limit:
				reasons["max_edges"] = true
				head = queue.size()
				break
			examined += 1
			var neighbor = edge[0][0] if reverse else edge[1][0]
			if resource != null:
				var labels := {}
				for point in edge:
					var label = idx.ports.get(point, {}).get("resource")
					if label:
						labels[label] = true
				if labels.size() != 1:
					reasons["unknown_resource"] = true
					records.append(Index.link(edge).merged({"kind": "frontier", "reason": "unknown_resource"}))
					continue
				if not labels.has(resource):
					continue
			if not parent.has(neighbor) and parent.size() >= node_limit:
				reasons["max_nodes"] = true
				continue
			var observed := Index.link(edge).merged({"kind": "connection", "depth": depth + 1})
			if resource != null and idx.active_targets.has(edge[0]):
				observed.transfer_eligible = idx.active_targets[edge[0]].has(edge[1])
			records.append(observed)
			if not parent.has(neighbor):
				parent[neighbor] = [current, edge]
				if resource != null and neighbors.get(neighbor):
					reasons["unverified_internal_route"] = true
					records.append({"kind": "frontier", "node_id": neighbor, "reason": "unverified_internal_route"})
				else:
					queue.append([neighbor, depth + 1])
			if destination == neighbor:
				break
	if mode == "path":
		if not parent.has(destination):
			var frontiers := records.filter(func(row): return row.kind == "frontier")
			return _result(mode, frontiers, reasons, {"found": false if reasons.is_empty() else null, "examined_edges": examined})
		var path := []
		var current = destination
		while parent[current] != null:
			var step: Array = parent[current]
			path.append(Index.link(step[1]).merged({"kind": "connection"}))
			current = step[0]
		path.reverse()
		return _result(mode, path, {}, {"found": true, "examined_edges": examined})
	for key in Index.sorted_keys(parent):
		records.append(_summary(idx.nodes.get(key, {"id": key})).merged({"kind": "node", "external": not idx.members.has(key)}))
	return _result(mode, records, reasons, {"visited_nodes": parent.size(), "examined_edges": examined})


static func _strong_components(ordered: Array, outgoing: Dictionary, incoming: Dictionary) -> Array:
	# Two iterative DFS passes keep graph depth independent of the GDScript stack.
	var seen := {}
	var finished := []
	for start in ordered:
		if seen.has(start):
			continue
		seen[start] = true
		var stack := [[start, outgoing[start].keys(), 0]]
		while not stack.is_empty():
			var frame: Array = stack.back()
			if frame[2] == frame[1].size():
				finished.append(frame[0])
				stack.pop_back()
			else:
				var child = frame[1][frame[2]]
				frame[2] += 1
				if not seen.has(child):
					seen[child] = true
					stack.append([child, outgoing[child].keys(), 0])
	seen.clear()
	finished.reverse()
	var components := []
	for start in finished:
		if seen.has(start):
			continue
		seen[start] = true
		var group := []
		var stack := [start]
		while not stack.is_empty():
			var node = stack.pop_back()
			group.append(node)
			for child in incoming[node]:
				if not seen.has(child):
					seen[child] = true
					stack.append(child)
		group.sort()
		components.append(group)
	components.sort()
	return components


static func _topology(idx: Index, mode: String, node_limit: int, edge_limit: int) -> Dictionary:
	var ordered := Index.sorted_keys(idx.members).slice(0, node_limit)
	var reasons := {}
	if ordered.size() < idx.members.size():
		reasons["max_nodes"] = true
	var outgoing := {}
	var incoming := {}
	for key in ordered:
		outgoing[key] = {}
		incoming[key] = {}
	var fanouts := {}
	var examined := 0
	for key in ordered:
		for edge in idx.outgoing.get(key, []):
			if examined == edge_limit:
				reasons["max_edges"] = true
				break
			examined += 1
			var source: Array = edge[0]
			var target = edge[1][0]
			fanouts[source] = fanouts.get(source, 0) + 1
			if incoming.has(target):
				outgoing[key][target] = true
				incoming[target][key] = true
	var records := []
	if reasons.is_empty():
		var seen := {}
		for start in ordered:
			if seen.has(start):
				continue
			seen[start] = true
			var stack := [start]
			while not stack.is_empty():
				var node = stack.pop_back()
				records.append({"kind": "component_member", "component_id": start, "node_id": node})
				for neighbor in Values.union_keys(outgoing[node], incoming[node]):
					if not seen.has(neighbor):
						seen[neighbor] = true
						stack.append(neighbor)
	for group in _strong_components(ordered, outgoing, incoming):
		if group.size() > 1 or outgoing[group[0]].has(group[0]):
			for key in group:
				records.append({"kind": "cycle_member", "component_id": group[0], "node_id": key})
	for key in ordered:
		if outgoing[key].size() > 1:
			records.append({"kind": "branch", "node_id": key, "observed_consumers": outgoing[key].size()})
		if reasons.is_empty() and outgoing[key].is_empty() and incoming[key].is_empty():
			records.append({"kind": "isolated_in_selection", "node_id": key})
	for point in Index.sorted_keys(fanouts):
		if fanouts[point] > 1:
			records.append(Index.port_ref(point).merged({"kind": "fanout", "observed_wires": fanouts[point]}))
	return _result(mode, records, reasons, {"examined_nodes": ordered.size(), "examined_edges": examined})


static func query(doc: Dictionary, args: Dictionary, index: Index = null) -> Dictionary:
	for spec in [["max_depth", 0, 12], ["max_nodes", 1, 500], ["max_edges", 1, 2000]]:
		if args.has(spec[0]):
			var value = args[spec[0]]
			if not value is int or value < spec[1] or value > spec[2]:
				return Values.failure("bad_request", "%s must be an integer from %d to %d." % spec)
	if args.get("direction", "upstream") not in ["upstream", "downstream"]:
		return Values.failure("bad_request", "Expected upstream or downstream.")
	var idx: Index = index if index != null else Index.new(doc)
	if not is_same(idx.snapshot, doc):
		return Values.failure("stale_snapshot", "The graph index belongs to another snapshot.")
	var mode: String = args.get("mode", "summary")
	var node_limit: int = args.get("max_nodes", 50)
	var edge_limit: int = args.get("max_edges", 256)
	match mode:
		"summary":
			return _result(mode, [], {}, idx.summary())
		"resources":
			return _resources(idx, args.get("resource"), node_limit, edge_limit)
		"boundary":
			var reasons := {}
			if not idx.boundary_known:
				reasons["boundary_not_captured"] = true
			if idx.boundary.size() > edge_limit:
				reasons["max_edges"] = true
			var records := []
			for edge in idx.boundary.slice(0, edge_limit):
				records.append(Index.link(edge).merged({
					"kind": "boundary", "direction": "outgoing" if idx.members.has(edge[0][0]) else "incoming",
				}))
			return _result(mode, records, reasons)
		"components", "topology":
			return _topology(idx, mode, node_limit, edge_limit)
		"search":
			return _search(idx, args, node_limit)
		"nodes":
			return _details(idx, args.get("node_ids"), node_limit, edge_limit)
		"trace", "path":
			return _walk(idx, args, mode, args.get("max_depth", 3), node_limit, edge_limit)
	return Values.failure("bad_request", "Unknown graph query mode '%s'." % mode)
