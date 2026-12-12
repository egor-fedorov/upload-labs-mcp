extends RefCounted

const Index := preload("graph_index.gd")
const Values := preload("analysis_values.gd")
const Diagnostics := preload("analysis_diagnostics.gd")


static func _changed(rows: Array, kind: String, ref: Dictionary, left: Dictionary, right: Dictionary, keys: Array) -> void:
	for key in keys:
		var old := Values.field(left, key)
		var new := Values.field(right, key)
		if not Values.same(old, new):
			rows.append(ref.merged({"kind": kind, "field": key, "before": old, "after": new}))


static func _compare_ports(rows: Array, ref: Dictionary, left: Dictionary, right: Dictionary) -> Dictionary:
	_changed(rows, "port_changed", ref, left, right, ["resource", "name", "direction", "role"])
	if left.has("active_targets") and right.has("active_targets"):
		var old_active := Index.endpoint_set(left.active_targets)
		var new_active := Index.endpoint_set(right.active_targets)
		for target in Values.union_keys(old_active, new_active):
			if old_active.has(target) != new_active.has(target):
				rows.append(ref.merged({"kind": "routing_changed", "target": Index.port_ref(target), "active": new_active.has(target)}))
	for key in ["count", "production", "required"]:
		var old := Values.metric(left, key)
		var new := Values.metric(right, key)
		if Values.same(old, new):
			continue
		var row := ref.merged({"kind": "measurement_changed", "metric": key, "before": old, "after": new})
		var old_num = Values.number(old)
		var new_num = Values.number(new)
		if old_num is Dictionary:
			return old_num
		if new_num is Dictionary:
			return new_num
		if old.get("unit") == new.get("unit") and old_num != null and new_num != null:
			row.delta = Values.delta(old_num, new_num)
		rows.append(row)
	return {}


static func _compare_node(rows: Array, a: Dictionary, b: Dictionary) -> Dictionary:
	var point := {"node_id": a.id}
	_changed(rows, "node_changed", point, a, b, ["type", "category", "name"])
	_changed(rows, "state_changed", point, a, b, ["paused"])
	for field in ["settings", "upgrade"]:
		var left: Dictionary = a[field] if a.get(field) else {}
		var right: Dictionary = b[field] if b.get(field) else {}
		_changed(rows, field + "_changed", point, left, right, Values.union_keys(left, right))
	var old_detail := a.get("ports") is Array
	var new_detail := b.get("ports") is Array
	if old_detail != new_detail:
		rows.append(point.merged({"kind": "port_coverage_changed", "before": old_detail, "after": new_detail}))
		return {}
	if not old_detail:
		return {}
	var old := Index.by_id(a.ports)
	var new := Index.by_id(b.ports)
	var keys := Values.union_keys(old, new)
	for key in keys:
		if old.has(key) != new.has(key):
			rows.append(point.merged({"kind": "port_added" if new.has(key) else "port_removed", "port_id": key}))
	for key in keys:
		if old.has(key) and new.has(key):
			var issue := _compare_ports(rows, point.merged({"port_id": key}), old[key], new[key])
			if issue:
				return issue
	return {}


static func _compare_groups(rows: Array, before: Array, after: Array) -> void:
	var old := Index.by_id(before)
	var new := Index.by_id(after)
	for key in Values.union_keys(old, new):
		var a: Dictionary = old.get(key, {})
		var b: Dictionary = new.get(key, {})
		if a.is_empty() or b.is_empty():
			rows.append({
				"kind": "group_added" if b else "group_removed",
				"group_id": key, "name": b.name if b else a.name,
			})
		elif a.name != b.name:
			rows.append({"kind": "group_renamed", "group_id": key, "before": a.name, "after": b.name})
		var old_members := Index.as_set(a.get("members", []))
		var new_members := Index.as_set(b.get("members", []))
		for member in Values.union_keys(old_members, new_members):
			if old_members.has(member) != new_members.has(member):
				rows.append({
					"kind": "group_member_added" if new_members.has(member) else "group_member_removed",
					"group_id": key, "node_id": member,
				})


static func compare(before: Dictionary, after: Dictionary) -> Dictionary:
	var issue := Values.compatible(before, after)
	if issue:
		return issue
	var left := Index.new(before)
	var right := Index.new(after)
	var records := []
	var keys := Values.union_keys(left.nodes, right.nodes)
	for key in keys:
		if left.nodes.has(key) != right.nodes.has(key):
			records.append({
				"kind": "node_added" if right.nodes.has(key) else "node_removed", "node_id": key,
				"name": right.nodes[key].name if right.nodes.has(key) else left.nodes[key].name,
			})
	for key in keys:
		if left.nodes.has(key) and right.nodes.has(key):
			if left.external.has(key) != right.external.has(key):
				records.append({"kind": "membership_changed", "node_id": key, "selected": right.members.has(key)})
			issue = _compare_node(records, left.nodes[key], right.nodes[key])
			if issue:
				return issue
	var old := Index.counted(left.physical_edges)
	var new := Index.counted(right.physical_edges)
	for kind in ["connection_added", "connection_removed"]:
		var missing := left if kind == "connection_added" else right
		var current := new if kind == "connection_added" else old
		var other := old if kind == "connection_added" else new
		for edge in Index.sorted_keys(current):
			var count: int = current[edge] - other.get(edge, 0)
			if count > 0:
				var a: String = edge[0][0]
				var b: String = edge[1][0]
				var visible := missing.detailed_nodes.has(a) or missing.detailed_nodes.has(b) or (missing.members.has(a) and missing.members.has(b))
				var limited: bool = missing.scoped and not visible
				records.append(Index.link(edge).merged({"kind": kind, "occurrences": count, "visibility_limited": limited}))
	_compare_groups(records, before.get("groups", []), after.get("groups", []))
	var observed := Diagnostics.findings(right)
	if observed.has("error"):
		return observed
	var compared := Diagnostics.changes(left, right, observed.records)
	if compared.has("error"):
		return compared
	for finding in compared.records:
		if finding.change != "persisted":
			records.append(finding.merged({"kind": "finding_changed"}, true))
	var counts := {}
	for row in records:
		counts[row.kind] = counts.get(row.kind, 0) + 1
	return {"result": {
		"before": Values.context(before), "after": Values.context(after), "counts": counts, "records": records,
	}}
