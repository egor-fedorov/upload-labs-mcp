extends SceneTree
## Exercises the shared state machine without starting Steam or opening a socket.

const Rpc := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/rpc.gd")
const Http := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/http.gd")
const Native := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/service.gd")
const Schema := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/schema.gd")
const History := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history.gd")
var service := Native.new()
var catalog := {}
var primary: String
var tick := 0
var session := "game"
var freeze := false
var watch_now := 0.0
var hold := false
var waiting := false
var failures := []
var pressure_replies := {}
var last_reply := {}
var last_scope := {}
var last_budget := ""
var fail_capture := ""
var many_nodes := false
signal resume_capture


func _initialize() -> void:
	var opts := OS.get_cmdline_user_args()
	primary = opts[1]
	service.configure(_read, primary, [opts[2]])
	var spec = JSON.parse_string(FileAccess.get_file_as_string("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/catalog.json"))
	for tool in spec.tools:
		catalog[tool.name] = tool.outputSchema
	run.call_deferred(Array(opts))


func _process(_delta: float) -> bool:
	service.pump()
	return false


func _read(method: String, params: Dictionary, request: RefCounted) -> Dictionary:
	assert(method == "capture_snapshot")
	last_scope = params.duplicate()
	last_budget = params.budget
	last_scope.erase("budget")
	if hold:
		waiting = true
		await resume_capture
		waiting = false
		if request.is_cancelled():
			return {"error": {"code": "cancelled", "message": "Capture cancelled at the live callback."}}
	if fail_capture:
		return {"error": {"code": fail_capture, "message": "Simulated capture failure."}}
	if not freeze:
		tick += 1
	var count := {"state": "exact_integer", "kind": "stock", "unit": "files", "exact": str(9007199254740993 + tick)}
	var gone := {"state": "unavailable", "unit": null}
	if many_nodes:
		var nodes := []
		for i in 120:
			nodes.append({"id":str(i), "name": "Node ".repeat(20), "type":"sample","category":"hacking","ports":[]})
		return {"result": {"schema_version":1,"session_id":session,"desktop_id":"desktop","game_version":"3.0.16",
			"phase":"post_tick","tick":tick,"monotonic_ms":tick*50,"captured_at":"2026-12-01T10:00:00Z",
			"scope":last_scope,"external_node_ids":[], "connections":[], "groups":[], "nodes":nodes}}
	return {"result": {
		"schema_version": 1, "session_id": session, "desktop_id": "desktop", "game_version": "3.0.16",
		"phase": "post_tick", "tick": tick, "monotonic_ms": tick * 50, "sim_time": tick * 0.05, "time_multiplier": 1,
		"captured_at": "2026-12-01T10:00:00Z", "scope": last_scope, "external_node_ids": [], "connections": [], "groups": [],
		"nodes": [{"id": "p", "type": "storage", "name": "Buffer", "paused": false, "category": "hacking",
			"settings": {"processing": false}, "ports": [{"id": "in", "name": "Input", "direction": "input",
			"source": null, "targets": [], "resource": "files", "count": null, "required": null, "production": null,
			"metrics": {"count": count, "required": gone, "production": gone}}]}],
		"test_extension": "x".repeat(4096),
	}}


func expect(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
		printerr("TEST FAILURE: ", message)


func tool(name_: String, args: Dictionary, owner := "alice", id: Variant = null) -> Dictionary:
	return await service.call_tool(name_, args, owner, id, catalog[name_])


func code(reply: Dictionary) -> String:
	return reply.get("error", {}).get("code", "")


func pressure_start(id: int) -> void:
	pressure_replies[id] = await tool("observe", {"action": "start"}, "pressure", id)


func pressure() -> void:
	hold = true
	# Repeated cancellations leave enough capacity for another concurrent start,
	# even while the old live reads are still blocked.
	for i in 12:
		pressure_start(i)
		if i >= 3:
			expect(service.watches.size() == 4, "four reserved starts")
			var full := await tool("observe", {"action": "start"}, "newcomer")
			expect(code(full) == "capacity_exceeded", "active watch pressure")
			service.cancel_request("pressure", i - 3)
			expect(service.watches.size() == 3, "cancel immediately releases slot")
	expect(service.watches.size() == 3, "three surviving starts")
	service.close_owner("pressure")
	release_capture()
	await process_frame
	expect(pressure_replies.size() == 12 and service.watches.is_empty(), "all pending reads see disconnect")
	for reply in pressure_replies.values():
		expect(code(reply) == "cancelled", "cancelled writer did not leave a handle")
	var tiny := History.new()
	for i in 32:
		expect(tiny.put("clientA", "cursor", {}, 100, 1, []).has("result"), "workspace cursor slots")
	expect(tiny.put("clientA", "cursor", {}, 100, 1, []).has("error"), "workspace cap")
	expect(tiny.put("clientB", "cursor", {}, 100, 1, []).has("result"), "different workspace has slots")
	tiny.drop_owner("clientA")
	expect(tiny.used == 100 and tiny.owner_bytes == {"clientB": 100}, "independent memory accounting")
	var key: String = tiny.entries.keys()[0]
	tiny.entries[key].expires = 0.0
	expect(code(tiny.lookup("clientB", key, "cursor")) == "cursor_expired" and tiny.used == 0, "expired handles release memory")
	var over := History.make_page({"records":[{"text":"x".repeat(History.PAGE_LIMIT)}]}, 0, true)
	expect(code(over) == "record_too_large", "single oversized record")


func held_call(name_: String, args: Dictionary) -> void:
	last_reply = await tool(name_, args, "alice", 31)


func release_capture() -> void:
	hold = false
	resume_capture.emit()


func run(args: Array) -> void:
	match args[0]:
		"runtime": await exercise()
		"delivery": await delivery_checks()
		"legacy_only":
			var archive := Native.Archives.new("", [args[2]])
			var schema := Schema.snapshot_schema()
			for i in int(args[3]):
				var checked := archive.open_archive("%032x" % i, schema)
				expect(checked.has("result"), "legacy archive %d: %s" % [i, checked.get("error", {})])
			var result := archive.save({}, null, func(): return false)
			expect(code(result) == "archive_io", "legacy folder remains read-only without a profile")
		"archives": await files(args[3], args[4], args[5])
		"race": await race(args[3])
	service.close()
	print(JSON.stringify({"failures": failures}))
	quit(0 if failures.is_empty() else 1)


func exercise() -> void:
	var captured := await tool("snapshot", {"scope": {"categories": ["hacking", "hacking"]}, "budget": "extended"})
	expect(captured.has("data"), "capture: " + str(captured))
	if not captured.has("data"):
		return
	var id: String = captured.data.snapshot_id
	expect(last_budget == "extended" and captured.data.scope.categories == ["hacking"], "wire scope normalization")
	expect(captured.data.source == "live_capture" and captured.data.node_count == 1, "live snapshot reference")
	var other := await tool("query_graph", {"snapshot_id": id}, "bob")
	expect(code(other) == "snapshot_expired", "private snapshot")
	var summary := await tool("query_graph", {"snapshot_id": id})
	expect(summary.get("data", {}).get("snapshot", {}).get("source") == "retained", "summary schema: " + str(summary))
	expect(service.history.entries[id].index != null, "per-snapshot graph index")
	var change := await tool("compare_snapshots", {"before": id, "capture_budget": "extended"})
	expect(change.has("data") and change.data.before_id == id and change.data.after_id != id, "comparison " + str(change))
	var before := service.history.entries.size()
	session = "another"
	for name_ in ["diagnose", "compare_snapshots"]:
		var stale := await tool(name_, {"before": id})
		expect(code(stale) == "stale_session" and service.history.entries.size() == before, "failed baseline transaction " + str(stale))
	session = "game"
	var failed := await service.call_tool("snapshot", {}, "alice", null, {"type": "string"})
	expect(code(failed) == "invalid_result" and service.history.entries.size() == before, "output validation rollback")
	var hold_bad := await service.call_tool("snapshot", {"action": "release", "snapshot_id": id}, "alice", null, {"type": "string"})
	expect(code(hold_bad) == "invalid_result" and service.history.entries.has(id), "uncommitted release")
	await tool("query_graph", {"mode": "path", "node_id": "p", "target_id": "unknown", "max_depth": 2})
	expect(last_scope.node_ids == ["p"] and last_scope.radius == 2 and last_scope.include_neighbors, "local path capture")
	var saved := await tool("snapshot", {"action": "save", "snapshot_id": id, "name": "  Straße  "})
	expect(saved.has("data") and saved.data.name == "Straße", "unicode archive save: " + str(saved))
	if not saved.has("data"):
		return
	lock_race()
	var listed := await tool("list_archives", {"query": "STRASSE"})
	expect(listed.has("data") and listed.data.records.size() == 1, "case-folded archive name")
	var opened := await tool("snapshot", {"action": "open", "archive_id": saved.data.archive_id}, "bob")
	expect(opened.has("data") and opened.data.source == "imported", "archive re-open: " + str(opened))
	var blocked := await tool("observe", {"action": "start", "capture_budget": "extended"})
	expect(code(blocked) == "bad_request", "background cannot request extended")
	await watches()
	var bad_cursor := await tool("query_graph", {"cursor": ""})
	expect(code(bad_cursor) == "bad_request", "empty continuation")
	var extra := await tool("list_archives", {"cursor": "abc.1", "query": "ignored"})
	expect(code(extra) == "bad_request", "mixed continuation")
	var freed := await tool("snapshot", {"action": "release", "snapshot_id": id})
	expect(freed.has("data") and freed.data.released and not service.history.entries.has(id), "release")
	var previous := service.history.entries.size()
	hold = true
	held_call("observe", {"action": "start"})
	expect(waiting, "pending first observation")
	service.cancel_request("alice", 31)
	release_capture()
	await process_frame
	expect(code(last_reply) == "cancelled" and service.history.entries.size() == previous and service.watches.is_empty(), "cancelled start rollback")
	service.close_owner("alice")
	expect(service.history.entries.size() == 1, "other owner survives disconnect")
	service.close_owner("bob")
	expect(service.history.used == 0 and service.history.entries.is_empty(), "all charges reclaimed")
	await pressure()
	service.history.memory_limit = 100
	var overflow := await tool("snapshot", {})
	expect(code(overflow) == "capacity_exceeded", "snapshot history memory quota")


func deadlines() -> void:
	service.watch_clock = func(): return watch_now
	for spec in [[1.0, 0.25, 4, 1, 3], [60.0, 2.0, 30, 28, 2], [2.1, 0.3, 10, 1, 6], [60.0, 1.0, 2, 1, 1]]:
		watch_now = 0.0
		var start := await tool("observe", {"action": "start", "duration_seconds": spec[0], "interval_seconds": spec[1], "max_samples": spec[2]})
		var id: String = start.data.watch_id
		for i in range(1, spec[3]):
			watch_now = i * spec[1]
			service.pump()
			while service.watches[id].inflight != null:
				await process_frame
		watch_now = spec[0]
		service.pump()
		for method in ["observe", "diagnose"]:
			var args := {"watch_id": id}
			if method == "observe":
				args.action = "read"
			var report: Dictionary = (await tool(method, args)).data
			expect(report.samples == spec[3] and report.missed == spec[4], "deadline count " + str(spec))
			expect(not report.complete and "sample_gaps" in report.limits_hit, "deadline coverage " + method)
			if method == "observe":
				while report.get("next_cursor") != null:
					report = (await tool(method, {"action": "read", "cursor": report.next_cursor})).data
				expect(report.records.back().get("intervals") == spec[4], "one final gap")
		service._drop(id)
	watch_now = 0.0
	var pending := await tool("observe", {"action": "start", "duration_seconds": 1, "interval_seconds": 0.25})
	var key: String = pending.data.watch_id
	hold = true
	watch_now = 0.25
	service.pump()
	expect(waiting, "pending at deadline")
	watch_now = 1.1
	release_capture()
	service.pump()
	var late: Dictionary = (await tool("observe", {"action": "read", "watch_id": key})).data
	expect(late.samples == 1 and late.missed == 3 and late.records.back().intervals == 3, "late completion counted once")
	service._drop(key)
	service.watch_clock = History.now


func watches() -> void:
	await deadlines()
	var start := await tool("observe", {"action": "start", "interval_seconds": 0.25, "max_samples": 3})
	expect(start.has("data") and start.data.samples == 1 and last_budget == "normal", "first observation: " + str(start))
	if not start.has("data"):
		return
	var id: String = start.data.watch_id
	expect(code(await tool("observe", {"action": "read", "watch_id": id}, "bob")) == "watch_expired", "private observation")
	while service.watches.has(id):
		await process_frame
	var report := await tool("observe", {"action": "read", "watch_id": id})
	expect(report.has("data") and report.data.reason == "sample_limit" and report.data.samples == 3 and report.data.complete, "sample limit: " + str(report))
	var diagnosis := await tool("diagnose", {"watch_id": id})
	var stock := {}
	var process_count := 0
	for row in diagnosis.get("data", {}).get("records", []):
		if row.kind == "stock_observation":
			stock = row
		if row.kind == "process_observation":
			process_count = row.idle_samples
	expect(stock.get("increased") == 2 and process_count == 3, "exact stock directions and process evidence: " + str(diagnosis))
	var ongoing := await tool("observe", {"action": "start", "interval_seconds": 0.25})
	id = ongoing.data.watch_id
	hold = true
	while not waiting:
		await process_frame
	var stopped := await tool("observe", {"action": "stop", "watch_id": id})
	release_capture()
	expect(stopped.data.reason == "requested" and stopped.data.samples == 1 and stopped.data.missed == 0, "stop while capture is pending")
	var read := await tool("observe", {"action": "read", "watch_id": id})
	expect(read.data.samples == 1 and not read.data.complete and "requested" in read.data.limits_hit, "no late sample after stop")
	freeze = true
	var repeated := await tool("observe", {"action": "start", "interval_seconds": 0.25, "max_samples": 2})
	id = repeated.data.watch_id
	while service.watches.has(id):
		await process_frame
	read = await tool("observe", {"action": "read", "watch_id": id})
	expect(read.data.missed == 1 and read.data.samples == 1 and "sample_gaps" in read.data.limits_hit, "duplicate ticks")
	freeze = false
	var limited := await tool("observe", {"action":"start", "interval_seconds":0.25})
	id = limited.data.watch_id
	service.watches[id].memory_limit_bytes = 1
	while service.watches.has(id):
		await process_frame
	read = await tool("observe", {"action":"read", "watch_id":id})
	expect(read.data.reason == "memory_limit" and not read.data.complete and read.data.samples == 1, "watch memory limit preserves earlier samples")
	var changed := await tool("observe", {"action": "start", "interval_seconds": 0.25})
	id = changed.data.watch_id
	session = "replacement"
	while service.watches.has(id):
		await process_frame
	read = await tool("observe", {"action": "read", "watch_id": id})
	expect(read.data.reason == "stale_session", "desktop generation changed")
	session = "game"
	fail_capture = "not_listening"
	var offline := await tool("observe", {"action": "start"})
	expect(offline.data.status == "stopped" and offline.data.reason == "not_listening" and offline.data.missed == 1, "disconnect gap")
	fail_capture = ""


func files(legacy_id: String, invalid_csv: String, missing: String) -> void:
	var imported := await tool("snapshot", {"action": "open", "archive_id": legacy_id})
	expect(imported.has("data") and imported.data.tick == 9007199254740993 and imported.data.name == "Old save", "schema-1 offline import: " + str(imported))
	if not imported.has("data"):
		return
	for id in invalid_csv.split(","):
		var invalid := await tool("snapshot", {"action": "open", "archive_id": id})
		expect(code(invalid) == "archive_invalid", "invalid import " + id + ": " + str(invalid))
	expect(code(await tool("snapshot", {"action": "open", "archive_id": missing})) == "archive_not_found", "missing ID")
	var listings := await tool("list_archives", {"query": "Page"})
	expect(listings.has("data") and listings.data.next_cursor != null, "bounded mixed archive results")
	if not listings.has("data") or listings.data.next_cursor == null:
		return
	var first: String = listings.data.next_cursor
	expect(code(await tool("query_graph", {"cursor": first})) == "cursor_expired", "wrong cursor tool")
	expect(code(await tool("list_archives", {"cursor": first}, "bob")) == "cursor_expired", "private cursor")
	var page := await tool("list_archives", {"cursor": first})
	expect(page == await tool("list_archives", {"cursor": first}), "repeatable continuation")
	var count: int = listings.data.records.size()
	while true:
		expect(History.wire_size(page.data) <= History.PAGE_LIMIT, "response byte budget")
		count += page.data.records.size()
		if page.data.next_cursor == null:
			break
		page = await tool("list_archives", {"cursor": page.data.next_cursor})
	expect(count == listings.data.matched and count == 72, "all matching archives returned")
	var saved := await tool("snapshot", {"action": "save", "snapshot_id": imported.data.snapshot_id})
	expect(saved.has("data"), "export imported archive")
	if saved.has("data"):
		print("EXPORTED ", saved.data.archive_id)


func lock_race() -> void:
	var dir := DirAccess.open(primary)
	var attempts := [0]
	var create := func(path: String):
		attempts[0] += 1
		if attempts[0] == 1:
			# Model a competing writer releasing the lock before the existence check.
			return ERR_ALREADY_EXISTS
		return dir.make_dir(path)
	var result := service.archive._lock(dir, func(): return false, create)
	expect(result.is_empty() and attempts[0] == 2, "retry a vanished lock")
	expect(dir.remove(service.archive.LOCK) == OK, "lock acquired by this writer")
	var cancelled := service.archive._lock(dir, func(): return true, create)
	expect(cancelled.error.code == "cancelled" and attempts[0] == 2, "cancel before acquisition")


func race(marker: String) -> void:
	var retained := await tool("snapshot", {})
	expect(retained.has("data"), "capture for concurrent save")
	if not retained.has("data"):
		return
	service.archive.quota = 7000
	var file := FileAccess.open(marker, FileAccess.WRITE)
	file.store_string("ready")
	file.close()
	while not FileAccess.file_exists(primary.get_base_dir().path_join("go")):
		await process_frame
	var saved := await tool("snapshot", {"action": "save", "snapshot_id": retained.data.snapshot_id})
	print("RACE ", "saved" if saved.has("data") else code(saved))


# Pump the RPC worker one phase at a time. This exercises the real formatter
# and encoder without relying on a socket closing in a particular millisecond.
class Reply:
	var reply := PackedByteArray()
	var last_activity := 0


func _page_read(_method: String, _params: Dictionary) -> Dictionary:
	return {"result": {"records": [], "next_cursor": "scan.1"}}


func delivery_checks() -> void:
	var rpc := Rpc.new()
	rpc.configure(service, _page_read)
	var dropped := []
	rpc.abandoned_scan.connect(func(prefix): dropped.append(prefix))
	var kept := await tool("snapshot", {}, "other")
	var baseline: int = service.history.used
	for test in [
		["snapshot", {}, "format"], ["observe", {"action": "start"}, "encode"],
		["observe", {"action": "start"}, "partial"], ["snapshot", {}, "cancel"],
		["snapshot", {}, "busy"], ["observe", {"action": "start"}, "503"],
		["get_graph_page", {}, "partial"], ["query_graph", {"mode": "search"}, "partial"],
	]:
		many_nodes = test[0] == "query_graph"
		var http := Http.new()
		var client := Reply.new()
		var request := {"jsonrpc":"2.0", "id":42, "method":"tools/call", "params":{"name":test[0],"arguments":test[1]}}
		http.serve(rpc, JSON.stringify(request).to_utf8_buffer(), client)
		while rpc.jobs.active.is_empty() and http.pending:
			await process_frame
		expect(service.requests.is_empty() and not rpc.jobs.active.is_empty(), "reached formatting " + str(test))
		expect(http.delivery.has("pending") or http.delivery.has("scan"), "owns a fresh handle " + str(test))
		if many_nodes:
			expect(http.delivery.pending.size() == 2, "fresh snapshot and analytics cursor")
		var duplicate := Http.new()
		duplicate.serve(rpc, JSON.stringify(request).to_utf8_buffer(), Reply.new())
		duplicate.finish(rpc, false)
		expect(rpc.http_deliveries.size() == 1, "duplicate cannot abort original")
		if test[2] == "format":
			http.finish(rpc, false)
		if test[2] == "busy":
			rpc.jobs.close()
		while not rpc.jobs.active.is_empty() and rpc.jobs.active[0].work.get_method() != "encode":
			rpc.jobs.pump()
			await process_frame
		if test[2] == "encode":
			http.finish(rpc, false)
		if test[2] == "cancel":
			var cancel := {"jsonrpc":"2.0", "method":"notifications/cancelled", "params":{"requestId":42}}
			await rpc.handle(cancel, "other")
			expect(not http.delivery.cancelled, "cancel isolated by workspace")
			await rpc.handle(cancel, http.owner)
			expect(http.delivery.cancelled, "late cancellation")
		if test[2] == "503":
			rpc.jobs.close()
		while not rpc.jobs.active.is_empty():
			rpc.jobs.pump()
			await process_frame
		if test[2] in ["503", "busy"]:
			expect(client.reply.get_string_from_ascii().begins_with("HTTP/1.1 503"), "worker refused delivery")
			rpc.jobs = Rpc.Jobs.new()
		http.finish(rpc, test[2] in ["503", "busy"])
		http.finish(rpc, false)
		expect(rpc.http_deliveries.is_empty() and rpc.graph_pages.is_empty(), "no undelivered page")
		expect(service.watches.is_empty(), "no orphan observations")
		expect(service.history.used == baseline and service.history.owner_bytes == {"other":baseline}, "delivery rollback " + str(test))
		expect(service.history.entries.has(kept.data.snapshot_id), "prior handle retained")
	expect(dropped == ["scan"], "only the abandoned first live page releases its scan")
	many_nodes = false
	var ok := Http.new()
	var request := {"jsonrpc":"2.0", "id":42, "method":"tools/call", "params":{"name":"observe","arguments":{"action":"start"}}}
	ok.serve(rpc, JSON.stringify(request).to_utf8_buffer(), Reply.new())
	while ok.pending:
		rpc.jobs.pump()
		await process_frame
	ok.finish(rpc, true)
	expect(service.watches.size() == 1, "delivered watch survives socket closure")
	service.close_owner(ok.owner)
	expect(service.history.used == baseline, "workspace close releases delivered watch")
	rpc.close()
