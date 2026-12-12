extends RefCounted
## Semantic checks shared by live captures and imported schema-1 documents.

const Schema := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/schema.gd")
const JsonSize := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_size.gd")
const MAX_SNAPSHOT := 8 * 1024 * 1024
const MEMORY_LIMIT := 64 * 1024 * 1024
const SAFE_INT := 9007199254740991
const ISO_TIMESTAMP := r"\A(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(\.\d+)?(Z|([+-])(\d{2}):(\d{2}))\z"


static func failure(code: String, stage: String, hint: String) -> Dictionary:
	return {"error": {
		"code": code, "stage": stage, "hint": hint.left(700),
		"retryable": code in ["timeout", "scene_loading", "not_listening", "capture_busy", "archive_busy"],
	}}


static func scope_of(raw: Variant) -> Dictionary:
	if raw == null:
		raw = {}
	if not raw is Dictionary:
		return failure("bad_request", "input", "Expected a snapshot scope.")
	var result := {"include_neighbors": false, "detail": "detailed", "radius": 0}
	for key in raw:
		var value = raw[key]
		match key:
			"categories", "group_ids", "node_ids":
				if value == null:
					continue
				if not value is Array or value.is_empty() or value.size() > 500:
					return failure("bad_request", "input", "Select 1 to 500 IDs per scope filter.")
				var ids := {}
				for id in value:
					if not id is String or id.is_empty():
						return failure("bad_request", "input", "Scope IDs must be nonempty strings.")
					ids[id] = true
				result[key] = ids.keys()
				result[key].sort()
			"radius":
				if not value is int or value < 0 or value > 12:
					return failure("bad_request", "input", "Select a radius from 0 to 12.")
				result[key] = value
			"include_neighbors":
				if not value is bool:
					return failure("bad_request", "input", "include_neighbors must be a boolean.")
				result[key] = value
			"detail":
				if value not in ["compact", "detailed"]:
					return failure("bad_request", "input", "Select compact or detailed data.")
				result[key] = value
			_:
				return failure("bad_request", "input", "Unexpected snapshot scope field.")
	if result.radius > 0 and not result.has("node_ids"):
		return failure("bad_request", "input", "A neighborhood radius requires node_ids.")
	return {"result": result}


static func timestamp(value: Variant) -> Variant:
	if not value is String:
		return null
	var parts := RegEx.create_from_string(ISO_TIMESTAMP).search(value)
	if parts == null:
		return null
	var y := parts.get_string(1).to_int()
	var m := parts.get_string(2).to_int()
	var d := parts.get_string(3).to_int()
	var h := parts.get_string(4).to_int()
	var minute := parts.get_string(5).to_int()
	var sec := parts.get_string(6).to_int()
	var offset_h := parts.get_string(10).to_int()
	var offset_m := parts.get_string(11).to_int()
	if y < 1 or m < 1 or m > 12 or d < 1 or h > 23 or minute > 59 or sec > 59 or offset_h > 23 or offset_m > 59:
		return null
	var leap := (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
	if d > [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]:
		return null
	var epoch := Time.get_unix_time_from_datetime_dict({
		"year": y, "month": m, "day": d, "hour": h, "minute": minute, "second": sec,
	})
	var offset := 3600 * offset_h + 60 * offset_m
	return epoch + parts.get_string(7).to_float() + (offset if parts.get_string(9) == "-" else -offset)


static func validated(doc: Variant, schema: Dictionary, imported: bool = false) -> Dictionary:
	var error := failure("archive_invalid", "archive", "Expected a bounded, valid schema-1 snapshot.") if imported else failure("invalid_result", "adapter", "The captured graph violates the schema-1 adapter contract.")
	if doc is Dictionary:
		if not JsonSize.fits(doc, MAX_SNAPSHOT):
			return failure("snapshot_too_large", "history", "Select a smaller snapshot (8 MiB maximum).")
	if schema.is_empty() or not Schema.accepts(doc, schema) or not doc.schema_version is int:
		return error
	var scope := scope_of(doc.scope)
	var captured = timestamp(doc.captured_at)
	if scope.has("error") or captured == null:
		return error
	var ids := {}
	for node in doc.nodes:
		if ids.has(node.id):
			return error
		ids[node.id] = true
	var external := {}
	for id in doc.external_node_ids:
		if not ids.has(id) or external.has(id):
			return error
		external[id] = true
	var groups := {}
	for group in doc.groups:
		if groups.has(group.id):
			return error
		groups[group.id] = true
		var members := {}
		for id in group.members:
			if not ids.has(id) or external.has(id) or members.has(id):
				return error
			members[id] = true
	for edge in doc.connections:
		if not ids.has(edge.from.node_id) or not ids.has(edge.to.node_id):
			return error
	for node in doc.nodes:
		if node.get("ports") == null:
			if scope.result.detail == "detailed" and not external.has(node.id) and node.get("adapter_state") != "unsupported":
				return error
			continue
		var port_ids := {}
		for port in node.ports:
			if port_ids.has(port.id):
				return error
			port_ids[port.id] = true
			for metric in port.get("metrics", {}).values():
				var exact = metric.get("exact")
				if metric.has("value") or (metric.state == "exact_integer") != (exact != null):
					return error
				if exact != null and (not exact.is_valid_int() or str(exact.to_int()) != exact):
					return error
			for key in ["count", "required", "production"]:
				var meta = port.get("metrics", {}).get(key)
				var number = port[key]
				if meta == null or (meta.state == "observed") != (number != null):
					return error
				if number is int and (number < -SAFE_INT or number > SAFE_INT):
					return error

	if not _valid_wires(doc):
		return error
	return {"result": {"doc": doc, "charge": charge(doc), "captured": captured}}


# A detailed output repeats each wire. A detailed input records one supplier,
# including when more than one identical wire is present.
static func _valid_wires(doc: Dictionary) -> bool:
	var detailed := {}
	var incoming := {}
	var outgoing := {}
	var wires := {}
	for node in doc.nodes:
		if node.get("ports") is Array:
			detailed[node.id] = true
	for edge in doc.connections:
		if detailed.has(edge.from.node_id) and detailed.has(edge.to.node_id):
			var key := [edge.from.node_id, edge.from.port_id, edge.to.node_id, edge.to.port_id]
			wires[key] = wires.get(key, 0) + 1
	for node in doc.nodes:
		if not detailed.has(node.id):
			continue
		for port in node.ports:
			var src = port.source
			if src != null and detailed.has(src.node_id):
				var key := [src.node_id, src.port_id, node.id, port.id]
				if port.direction not in ["input", "bidirectional"] or not wires.has(key):
					return false
				incoming[key] = true
			for dst in port.targets:
				if not detailed.has(dst.node_id):
					continue
				var key := [node.id, port.id, dst.node_id, dst.port_id]
				if port.direction not in ["output", "bidirectional"] or not wires.has(key):
					return false
				outgoing[key] = outgoing.get(key, 0) + 1
	return incoming.size() == wires.size() and outgoing == wires


static func charge(value: Variant) -> int:
	# Conservative Variant/container charges are independent of allocator and build.
	# Count aliases each time; a shared graph row can never evade the quota.
	if value is Dictionary:
		var size: int = 128 + value.size() * 96
		for key in value:
			size += charge(key) + charge(value[key])
			if size > MEMORY_LIMIT:
				break
		return size
	if value is Array:
		var size: int = 64 + value.size() * 32
		for child in value:
			size += charge(child)
			if size > MEMORY_LIMIT:
				break
		return size
	if value is String or value is StringName:
		return 32 + str(value).length() * 4
	return 16
