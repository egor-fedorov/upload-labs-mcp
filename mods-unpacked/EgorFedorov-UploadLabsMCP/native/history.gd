extends RefCounted
## Only the main thread mutates handles. Their document and cursor payloads are immutable.

const Model := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history_model.gd")
const TTL := 900.0
const CURSOR_TTL := 120.0
const MAX_OWNER_HANDLES := 32
const MAX_PROCESS_HANDLES := 64
const PAGE_LIMIT := 16 * 1024
const CURSOR_RESERVE := "ffffffffffffffffffffffffffffffff.999999999"

var entries := {}
var used := 0
var owner_bytes := {}
var memory_limit := Model.MEMORY_LIMIT


static func now() -> float:
	return Time.get_ticks_usec() / 1000000.0


static func token() -> String:
	return Crypto.new().generate_random_bytes(16).hex_encode()


func sweep() -> void:
	var stamp := now()
	for id in entries.keys():
		if entries[id].expires <= stamp:
			drop(id)


func put(owner: String, kind: String, value: Variant, cost: int, ttl: float, pending: Array) -> Dictionary:
	sweep()
	var count := 0
	var owner_count := 0
	for entry in entries.values():
		if entry.kind == kind:
			count += 1
			if entry.owner == owner:
				owner_count += 1
	if owner_count >= MAX_OWNER_HANDLES or count >= MAX_PROCESS_HANDLES or used + cost > memory_limit:
		return Model.failure("capacity_exceeded", "history", "Release old handles or select a smaller scope to fit the history budget.")
	var id := token()
	entries[id] = {"owner": owner, "kind": kind, "value": value, "cost": cost, "expires": now() + ttl, "index": null}
	used += cost
	owner_bytes[owner] = owner_bytes.get(owner, 0) + cost
	pending.append(id)
	return {"result": id}


func lookup(owner: String, id: Variant, kind: String) -> Dictionary:
	var entry = entries.get(id)
	if entry != null and entry.expires <= now():
		drop(id)
		entry = null
	if entry == null or entry.owner != owner or entry.kind != kind:
		return Model.failure(kind + "_expired", "history", "Unknown or expired %s for this client." % kind)
	return {"result": entry}


func grow(id: String, bytes: int) -> bool:
	sweep()
	if not entries.has(id) or used + bytes > memory_limit:
		return false
	entries[id].cost += bytes
	owner_bytes[entries[id].owner] += bytes
	used += bytes
	return true


func drop(id: String) -> void:
	if entries.has(id):
		var entry: Dictionary = entries[id]
		used -= int(entry.cost)
		owner_bytes[entry.owner] -= int(entry.cost)
		if owner_bytes[entry.owner] == 0:
			owner_bytes.erase(entry.owner)
		entries.erase(id)


func drop_owner(owner: String) -> void:
	for id in entries.keys():
		if entries[id].owner == owner:
			drop(id)


func snapshot_ref(id: String, entry: Dictionary, fresh: bool = false) -> Dictionary:
	var value: Dictionary = entry.value
	var doc: Dictionary = value.doc
	var evaluated := Time.get_unix_time_from_system()
	var result := {
		"snapshot_id": id, "schema_version": 1, "session_id": doc.session_id, "desktop_id": doc.desktop_id,
		"phase": doc.phase, "tick": doc.tick, "game_version": doc.game_version, "captured_at": doc.captured_at,
		"monotonic_ms": doc.monotonic_ms, "scope": doc.scope,
		"source": "imported" if value.imported else ("live_capture" if fresh else "retained"),
		"evaluated_at": Time.get_datetime_string_from_unix_time(int(evaluated)) + "Z",
		"age_seconds": maxf(0, evaluated - value.captured),
		"node_count": doc.nodes.size() - doc.external_node_ids.size(), "external_count": doc.external_node_ids.size(),
		"connection_count": doc.connections.size(), "expires_in_seconds": maxi(0, int(entry.expires - now())),
	}
	for key in ["capture_us", "serialize_us", "sim_time", "time_multiplier"]:
		if doc.has(key):
			result[key] = doc[key]
	return result


static func wire_size(data: Dictionary) -> int:
	var encoded := JSON.stringify({"data": data}, "", false, true)
	return 256 + encoded.to_utf8_buffer().size() + JSON.stringify(encoded).to_utf8_buffer().size()


static func make_page(result: Dictionary, start: int, first: bool) -> Dictionary:
	var records: Array = result.records
	if not first and (start < 0 or start >= records.size()):
		return Model.failure("cursor_expired", "history", "The page offset is outside this result.")
	var page := result.duplicate()
	page.merge({
		"records": [], "offset": start, "total_records": records.size(), "next_cursor": CURSOR_RESERVE,
		"complete": result.get("complete", true),
	}, true)
	if not Model.JsonSize.fits(page, PAGE_LIMIT):
		return Model.failure("record_too_large", "output", "Query metadata exceeds the page limit.")
	var size := wire_size(page)
	if size > PAGE_LIMIT:
		return Model.failure("record_too_large", "output", "Query metadata exceeds the page limit.")
	for i in range(start, records.size()):
		var record = records[i]
		var added := PAGE_LIMIT + 1
		if Model.JsonSize.fits(record, PAGE_LIMIT - size):
			var encoded := JSON.stringify(record, "", false, true)
			added = encoded.to_utf8_buffer().size() + JSON.stringify(encoded).to_utf8_buffer().size() + 2
		if size + added > PAGE_LIMIT:
			if page.records.is_empty():
				return Model.failure("record_too_large", "output", "One record exceeds a page. Narrow the requested detail.")
			break
		page.records.append(record)
		size += added
	var end: int = start + page.records.size()
	page.next_cursor = null
	var cost := Model.charge(result) if first and end < records.size() else 0
	return {"result": {"page": page, "next": end if end < records.size() else -1, "cost": cost}}


func read_cursor(owner: String, tool: String, cursor: Variant) -> Dictionary:
	if not cursor is String or cursor.is_empty():
		return Model.failure("bad_request", "input", "Pass a nonempty continuation cursor.")
	var parts: PackedStringArray = cursor.split(".")
	if parts.size() != 2 or parts[1].length() > 9 or not parts[1].is_valid_int() or not parts[1][0].is_valid_int():
		return Model.failure("cursor_expired", "history", "Use the cursor returned by this query.")
	var entry := lookup(owner, parts[0], "cursor")
	if entry.has("error"):
		return entry
	if entry.result.value.tool != tool:
		return Model.failure("cursor_expired", "history", "Continue this cursor with the tool that created it.")
	return {"result": {"token": parts[0], "offset": parts[1].to_int(), "result": entry.result.value.result}}
