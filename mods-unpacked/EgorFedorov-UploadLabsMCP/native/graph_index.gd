extends RefCounted
## An immutable index of physical wires, plus references across a selected boundary.
## Array keys represent (node, port) and (from, to) tuples without delimiter collisions.

var snapshot: Dictionary
var nodes := {}
var external := {}
var members := {}
var detailed_nodes := {}
var ports := {}
var resources := {}
var active_targets := {}
var edges := []
var boundary := []
var physical_edges := []
var outgoing := {}
var incoming := {}
var scoped := false
var boundary_known := false


static func endpoint(ref: Dictionary) -> Array:
	return [ref.node_id, ref.port_id]


static func port_ref(point: Array) -> Dictionary:
	return {"node_id": point[0], "port_id": point[1]}


static func link(edge: Array) -> Dictionary:
	return {"from": port_ref(edge[0]), "to": port_ref(edge[1])}


static func sorted_keys(values: Dictionary) -> Array:
	var result := values.keys()
	result.sort()
	return result


static func as_set(values: Array) -> Dictionary:
	var result := {}
	for item in values:
		result[item] = true
	return result


static func by_id(rows: Array) -> Dictionary:
	var result := {}
	for row in rows:
		result[row.id] = row
	return result


static func endpoint_set(refs: Array) -> Dictionary:
	var result := {}
	for ref in refs:
		result[endpoint(ref)] = true
	return result


static func counted(values: Array) -> Dictionary:
	var result := {}
	for item in values:
		result[item] = result.get(item, 0) + 1
	return result


static func _union_counts(first: Array, second: Dictionary) -> Array:
	# Two representations of one physical connection can overlap. Keep parallel wires.
	var counts := counted(first)
	for edge in second:
		counts[edge] = maxi(counts.get(edge, 0), second[edge])
	var items := []
	for edge in sorted_keys(counts):
		for _copy in counts[edge]:
			items.append(edge)
	return items


func _init(doc: Dictionary) -> void:
	snapshot = doc
	nodes = by_id(doc.nodes)
	external = as_set(doc.get("external_node_ids", []))
	for key in nodes:
		if not external.has(key):
			members[key] = true
		var node: Dictionary = nodes[key]
		if not node.get("ports") is Array:
			continue
		detailed_nodes[key] = true
		var labels := {}
		for port in node.ports:
			var point := [key, port.id]
			ports[point] = port
			if port.has("active_targets"):
				active_targets[point] = endpoint_set(port.active_targets)
			if port.get("resource") is String:
				labels[port.resource] = true
		resources[key] = labels

	for connection in doc.connections:
		edges.append([endpoint(connection["from"]), endpoint(connection.to)])
	edges.sort()
	var crossings := []
	for edge in edges:
		if members.has(edge[0][0]) != members.has(edge[1][0]):
			crossings.append(edge)
	var references := {}
	for point in ports:
		if not members.has(point[0]):
			continue
		var port: Dictionary = ports[point]
		var source = port.get("source")
		if source and not members.has(source.node_id):
			var edge := [endpoint(source), point]
			references[edge] = references.get(edge, 0) + 1
		for target in port.get("targets", []):
			if not members.has(target.node_id):
				var edge := [point, endpoint(target)]
				references[edge] = references.get(edge, 0) + 1

	boundary = _union_counts(crossings, references)
	physical_edges = edges if references.is_empty() else _union_counts(edges, references)
	var scope: Dictionary = doc.get("scope", {})
	scoped = scope.get("categories") or scope.get("group_ids") or scope.get("node_ids")
	boundary_known = not scoped or scope.get("include_neighbors", false) or detailed_nodes.has_all(members.keys())
	for edge in physical_edges:
		var source = edge[0][0]
		var target = edge[1][0]
		if not outgoing.has(source):
			outgoing[source] = []
		if not incoming.has(target):
			incoming[target] = []
		outgoing[source].append(edge)
		incoming[target].append(edge)


func summary() -> Dictionary:
	var suppliers := {}
	var consumers := {}
	for edge in boundary:
		if not members.has(edge[0][0]):
			suppliers[edge[0][0]] = true
		if not members.has(edge[1][0]):
			consumers[edge[1][0]] = true
	var detailed := 0
	for key in detailed_nodes:
		if members.has(key):
			detailed += 1
	return {
		"selected_nodes": members.size(), "external_nodes": external.size(), "detailed_nodes": detailed,
		"observed_ports": ports.size(), "connections": edges.size(), "boundary_complete": boundary_known,
		"external_suppliers": suppliers.size(), "external_consumers": consumers.size(),
	}


func named_endpoint(point: Array) -> Dictionary:
	return port_ref(point).merged({
		"node_name": nodes.get(point[0], {}).get("name"),
		"port_name": ports.get(point, {}).get("name"),
	})
