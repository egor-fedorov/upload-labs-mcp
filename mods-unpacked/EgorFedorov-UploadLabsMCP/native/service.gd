extends RefCounted
## Stateful analysis shared by the game's HTTP endpoint and the headless stdio host.
## The owner thread alone commits handles. Workers see immutable, detached inputs.

const Analysis := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/analysis.gd")
const Archives := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history_archive.gd")
const History := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history.gd")
const Jobs := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/jobs.gd")
const Model := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history_model.gd")
const Observation := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/observation.gd")
const Schema := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/schema.gd")
const MAX_REQUESTS := 16
const MAX_WATCHES := 4

class Request:
	var owner: String
	var id: Variant
	var pending := []
	var drop_on_success := []
	var mutex := Mutex.new()
	var cancelled := false

	func _init(client: String, request_id: Variant = null) -> void:
		owner = client
		id = request_id

	func cancel() -> void:
		mutex.lock()
		cancelled = true
		mutex.unlock()

	func is_cancelled() -> bool:
		mutex.lock()
		var result := cancelled
		mutex.unlock()
		return result

var history := History.new()
var jobs := Jobs.new()
var archive: Archives
var live: Callable
var snapshot_schema := {}
var requests := []
var watches := {}
var watch_clock: Callable = History.now
var next_sweep := 0.0
var closed := false


func configure(reader: Callable, archive_dir: String, legacy_dirs: Array = []) -> void:
	live = reader
	archive = Archives.new(archive_dir, legacy_dirs)
	snapshot_schema = Schema.snapshot_schema()
	if closed:
		jobs = Jobs.new()
		closed = false


static func _bad(hint: String) -> Dictionary:
	return Model.failure("bad_request", "input", hint)


static func _cancelled() -> Dictionary:
	return Model.failure("cancelled", "request", "The operation was cancelled.")


func _run(work: Callable, request: Request) -> Dictionary:
	if request.is_cancelled() or closed:
		return _cancelled()
	var reply = await jobs.run(work)
	if request.is_cancelled() or closed:
		return _cancelled()
	if reply == null:
		return Model.failure("capture_busy", "worker", "The analytics workers are busy. Retry shortly.")
	return reply


static func _validate_outcome(result: Dictionary, schema: Dictionary) -> Dictionary:
	if History.wire_size(result.data) > History.PAGE_LIMIT:
		return Model.failure("record_too_large", "output", "Narrow the selection or reduce the detail.")
	if not schema.is_empty() and not Schema.accepts(result, schema):
		return Model.failure("invalid_result", "output", "The analysis produced an invalid response.")
	return result


func call_tool(name_: String, args: Dictionary, owner: String, request_id: Variant = null, output_schema: Dictionary = {}, delivery: Variant = null) -> Dictionary:
	if closed:
		return _cancelled()
	if requests.size() >= MAX_REQUESTS:
		return Model.failure("capture_busy", "request", "The analytics request limit has been reached.")
	var request := Request.new(owner, request_id)
	if request_id != null:
		for active in requests:
			if active.owner == owner and active.id == request_id:
				return _bad("A request with this ID is already in progress.")
	requests.append(request)
	var reply := await _dispatch(name_, args, request)
	if not reply.has("error") and not request.is_cancelled():
		reply = await _run(_validate_outcome.bind({"data": reply.result}, output_schema), request)
	if request.is_cancelled():
		reply = _cancelled()
	var discard: Array = request.pending if reply.has("error") else request.drop_on_success
	for handle in discard:
		_drop(handle)
	if delivery != null and not reply.has("error"):
		delivery.pending = request.pending
	requests.erase(request)
	return reply


func _dispatch(tool: String, args: Dictionary, request: Request) -> Dictionary:
	var cursor = args.get("cursor")
	if cursor != null:
		var valid: bool = args.size() == 1 if tool != "observe" else args.size() == 2 and args.get("action") == "read"
		if not valid or not cursor is String or cursor.is_empty() or tool == "snapshot":
			return _bad("Continue with a nonempty cursor alone; for observe, also pass action=read.")
		var found := history.read_cursor(request.owner, tool, cursor)
		if found.has("error"):
			return found
		return await _page(tool, found.result.result, request, found.result.offset, found.result.token)
	match tool:
		"snapshot":
			return await _snapshot(args, request)
		"query_graph":
			return await _query_graph(args, request)
		"compare_snapshots":
			return await _compare(args, request)
		"diagnose":
			return await _diagnose(args, request)
		"observe":
			return await _observe(args, request)
		"list_archives":
			var listed := await _run(archive.list_archives.bind(args.get("query"), request.is_cancelled), request)
			if listed.has("error"):
				return listed
			return await _page(tool, listed.result, request)
	return _bad("Unknown analysis tool.")


func _capture(raw: Variant, budget: String, request: Request) -> Dictionary:
	var normalized := Model.scope_of(raw)
	if normalized.has("error"):
		return normalized
	if not live.is_valid():
		return Model.failure("not_listening", "connection", "Start Upload Labs and enable its MCP server in Preferences.")
	if request.is_cancelled():
		return _cancelled()
	var params: Dictionary = normalized.result
	params.budget = budget
	var reply: Variant = await live.call("capture_snapshot", params, request)
	if request.is_cancelled() or closed:
		return _cancelled()
	if not reply is Dictionary:
		return Model.failure("invalid_result", "adapter", "Expected a snapshot response from the game.")
	if reply.has("error"):
		var error: Dictionary = reply.error
		return Model.failure(error.get("code", "bridge_error"), error.get("stage", "connection"), error.get("message", error.get("hint", "Capture failed.")))
	return await _run(Model.validated.bind(reply.get("result"), snapshot_schema), request)


func _retain(checked: Dictionary, request: Request, imported: bool = false) -> Dictionary:
	checked.imported = imported
	var stored := history.put(request.owner, "snapshot", checked, checked.charge + 512, History.TTL, request.pending)
	if stored.has("error"):
		return stored
	var id: String = stored.result
	return {"result": {"ref": history.snapshot_ref(id, history.entries[id], true), "entry": history.entries[id]}}


func _resolve(id: Variant, raw_scope: Variant, budget: Variant, request: Request) -> Dictionary:
	if id != null:
		if raw_scope != null or budget != null:
			return _bad("Select a retained snapshot or request a fresh scope.")
		var found := history.lookup(request.owner, id, "snapshot")
		if found.has("error"):
			return found
		return {"result": {"ref": history.snapshot_ref(id, found.result), "entry": found.result}}
	var checked := await _capture(raw_scope, budget if budget != null else "normal", request)
	if checked.has("error"):
		return checked
	return _retain(checked.result, request)


func _snapshot(args: Dictionary, request: Request) -> Dictionary:
	var action = args.get("action", "capture")
	var id = args.get("snapshot_id")
	var archive_id = args.get("archive_id")
	var name_ = args.get("name")
	var budget = args.get("budget", "normal")
	if name_ != null and action != "save":
		return _bad("An archive name applies only to save.")
	if action == "capture" and id == null and archive_id == null and budget in ["normal", "extended"]:
		var resolved := await _resolve(null, args.get("scope"), budget, request)
		return resolved if resolved.has("error") else {"result": resolved.result.ref}
	if args.get("scope") != null or budget != "normal":
		return _bad("A scope or capture budget applies only to a manual capture.")
	if action == "open" and id == null and archive_id != null:
		var checked := await _run(archive.open_archive.bind(archive_id, snapshot_schema), request)
		if checked.has("error"):
			return checked
		var retained := _retain(checked.result, request, true)
		if retained.has("error"):
			return retained
		var ref: Dictionary = retained.result.ref
		ref.merge({"archive_id": archive_id, "name": checked.result.name})
		return {"result": ref}
	if action in ["release", "save"] and id is String and not id.is_empty() and archive_id == null:
		var entry := history.lookup(request.owner, id, "snapshot")
		if entry.has("error"):
			return entry
		var ref := history.snapshot_ref(id, entry.result)
		if action == "release":
			ref.released = true
			ref.expires_in_seconds = 0
			request.drop_on_success.append(id)
		else:
			var saved := await _run(archive.save.bind(entry.result.value.doc, name_, request.is_cancelled), request)
			if saved.has("error"):
				return saved
			ref.merge(saved.result)
		return {"result": ref}
	return _bad("Use a scope for capture, a snapshot ID for save/release, or an archive ID for open.")


func _page(tool: String, result: Dictionary, request: Request, offset: int = 0, token: String = "") -> Dictionary:
	var sized := await _run(History.make_page.bind(result, offset, token.is_empty()), request)
	if sized.has("error"):
		return sized
	var value: Dictionary = sized.result
	if value.next >= 0:
		if token.is_empty():
			var handle := history.put(request.owner, "cursor", {"tool": tool, "result": result}, value.cost + 512, History.CURSOR_TTL, request.pending)
			if handle.has("error"):
				return handle
			token = handle.result
		value.page.next_cursor = "%s.%s" % [token, value.next]
	return {"result": value.page}


static func _indexed_query(doc: Dictionary, args: Dictionary, index: Variant, local_walk: bool) -> Dictionary:
	var cost := 0
	if index == null:
		index = Analysis.build_index(doc)
		cost = 1024 + index.nodes.size() * 768 + index.ports.size() * 1024 + index.physical_edges.size() * 1536
	var reply: Dictionary
	if local_walk and args.get("mode") == "path" and not index.nodes.has(args.target_id):
		reply = {"result": {"mode": "path", "found": null, "complete": false, "records": [], "limits_hit": ["target_outside_captured_neighborhood"]}}
	else:
		reply = Analysis.query(doc, args, index)
	if not reply.has("error"):
		reply.index = index
		reply.cost = cost
	return reply


func _query_graph(args: Dictionary, request: Request) -> Dictionary:
	var mode = args.get("mode", "summary")
	var node = args.get("node_id")
	var ids = args.get("node_ids")
	var id = args.get("snapshot_id")
	var scope_ = args.get("scope")
	if (mode == "nodes" and not ids) or (mode in ["trace", "path"] and not node) or (mode == "path" and not args.get("target_id")):
		return _bad("Pass the requested node IDs and a target ID when searching for a path.")
	var local_walk: bool = id == null and scope_ == null and mode in ["trace", "path"]
	if local_walk:
		scope_ = {"node_ids": [node], "radius": args.get("max_depth", 3), "include_neighbors": true}
	elif scope_ == null and id == null and mode == "nodes":
		scope_ = {"node_ids": ids}
	var resolved := await _resolve(id, scope_, args.get("capture_budget"), request)
	if resolved.has("error"):
		return resolved
	var entry: Dictionary = resolved.result.entry
	var ref: Dictionary = resolved.result.ref
	var answer := await _run(_indexed_query.bind(entry.value.doc, args, entry.index, local_walk), request)
	if answer.has("error"):
		return answer
	if entry.index == null and history.grow(ref.snapshot_id, answer.cost):
		entry.index = answer.index
	answer.result.snapshot = ref
	return await _page("query_graph", answer.result, request)


func _compare(args: Dictionary, request: Request) -> Dictionary:
	var before = args.get("before")
	var after = args.get("after")
	var capture_budget = args.get("capture_budget")
	if not before:
		return _bad("Pass the baseline snapshot ID.")
	var base := history.lookup(request.owner, before, "snapshot")
	if base.has("error"):
		return base
	var left: Dictionary = base.result.value.doc
	var right: Dictionary
	var checked := {}
	if after != null:
		if capture_budget != null:
			return _bad("A capture budget applies only to a new snapshot.")
		var stored := history.lookup(request.owner, after, "snapshot")
		if stored.has("error"):
			return stored
		right = stored.result.value.doc
	else:
		checked = await _capture(left.scope, capture_budget if capture_budget != null else "normal", request)
		if checked.has("error"):
			return checked
		right = checked.result.doc
	var diff := await _run(Analysis.compare.bind(left, right), request)
	if diff.has("error"):
		return diff
	if after == null:
		var retained := _retain(checked.result, request)
		if retained.has("error"):
			return retained
		after = retained.result.ref.snapshot_id
	diff.result.merge({"before_id": before, "after_id": after})
	return await _page("compare_snapshots", diff.result, request)


func _diagnose(args: Dictionary, request: Request) -> Dictionary:
	if args.get("watch_id") != null:
		for key in ["snapshot_id", "scope", "before", "budget", "capture_budget"]:
			if args.get(key) != null:
				return _bad("Pass a watch ID alone to explain observations.")
		return await _report(args.watch_id, request, true)
	var base = null
	if args.get("before") != null:
		var stored := history.lookup(request.owner, args.before, "snapshot")
		if stored.has("error"):
			return stored
		base = stored.result.value.doc
	var resolved := await _resolve(args.get("snapshot_id"), args.get("scope"), args.get("capture_budget"), request)
	if resolved.has("error"):
		return resolved
	var diagnosis := await _run(Analysis.diagnose.bind(resolved.result.entry.value.doc, args, base), request)
	if diagnosis.has("error"):
		return diagnosis
	diagnosis.result.snapshot = resolved.result.ref
	return await _page("diagnose", diagnosis.result, request)


func _observe(args: Dictionary, request: Request) -> Dictionary:
	if args.has("capture_budget"):
		return _bad("Observations always use the normal capture budget.")
	var action = args.get("action")
	var id = args.get("watch_id")
	if action == "start" and id == null:
		var scope_ := Model.scope_of(args.get("scope"))
		if scope_.has("error"):
			return scope_
		var interval = args.get("interval_seconds", 2)
		var duration = args.get("duration_seconds", 60)
		var samples = args.get("max_samples", 600)
		var mib = args.get("memory_mib", 16)
		if (not interval is float and not interval is int) or (not duration is float and not duration is int) or not samples is int or not mib is int:
			return _bad("Expected numeric observation limits.")
		if interval < 0.25 or interval > 600 or duration <= 0 or duration > 600 or samples < 1 or samples > 600 or mib < 1 or mib > 64:
			return _bad("Use a 0.25–600 s interval, up to 600 s, 1–600 samples and 1–64 MiB.")
		if watches.size() >= MAX_WATCHES:
			return Model.failure("capacity_exceeded", "observation", "Four observations are already active.")
		var start: float = watch_clock.call()
		var first_read := Request.new(request.owner)
		var state := {
			"status": "running", "reason": null, "samples": 0, "missed": 0, "ticks": {}, "context": null,
			"scope": scope_.result, "interval_seconds": interval, "duration_seconds": duration,
			"max_samples": samples, "memory_limit_bytes": mib * 1024 * 1024, "rows": [],
			"started": start, "inflight": first_read, "owner": request.owner,
		}
		var handle := history.put(request.owner, "watch", state, Model.charge(state), INF, request.pending)
		if handle.has("error"):
			return handle
		id = handle.result
		watches[id] = state
		await _sample(id, state, first_read)
		return _cancelled() if request.is_cancelled() else {"result": Observation.info(id, state)}
	if not id or args.get("scope") != null or action not in ["read", "stop"]:
		return _bad("Use a scope to start, or a watch ID to read or stop.")
	if action == "read":
		return await _report(id, request, false)
	var found := history.lookup(request.owner, id, "watch")
	if found.has("error"):
		return found
	if watches.has(id):
		var state: Dictionary = found.result.value
		if state.inflight != null:
			state.inflight.cancel()
		_finish(id, state, "requested")
	return {"result": Observation.info(id, found.result.value)}


func _report(id: Variant, request: Request, findings: bool) -> Dictionary:
	var found := history.lookup(request.owner, id, "watch")
	if found.has("error"):
		return found
	var state: Dictionary = found.result.value
	var details := Observation.info(id, state)
	details.elapsed_seconds = state.get("finished", watch_clock.call()) - state.started
	# Rows never change once appended. A shallow array copy pins the report's cutoff.
	var report := await _run(Observation.report.bind(details, state.rows.duplicate(), findings), request)
	if report.has("error"):
		return report
	return await _page("diagnose" if findings else "observe", report.result, request)


func _finish(id: String, state: Dictionary, reason: String) -> void:
	if not watches.has(id):
		return
	watches.erase(id)
	state.status = "stopped"
	state.reason = reason
	state.finished = watch_clock.call()
	state.inflight = null
	if history.entries.has(id):
		history.entries[id].expires = History.now() + History.TTL


func _append(id: String, state: Dictionary, row: Dictionary, bytes: int) -> bool:
	if not history.entries.has(id):
		return false
	if history.entries[id].cost + bytes > state.memory_limit_bytes or not history.grow(id, bytes):
		_finish(id, state, "memory_limit")
		return false
	state.rows.append(row)
	return true


func _gap(id: String, state: Dictionary, row: Dictionary, missed: int = 1) -> void:
	state.missed += missed
	row.kind = "gap"
	_append(id, state, row, Model.charge(row) + 128)


func _missed_slots(id: String, state: Dictionary, elapsed: float) -> void:
	var slots := Observation.elapsed_slots(elapsed, state.duration_seconds, state.interval_seconds, state.max_samples)
	var skipped: int = slots - state.samples - state.missed
	if skipped > 0:
		_gap(id, state, {"reason": "deadline_missed", "intervals": skipped, "at_seconds": elapsed}, skipped)


func _expired(id: String, state: Dictionary, now: float) -> bool:
	if now < state.started + state.duration_seconds:
		return false
	if state.inflight != null:
		state.inflight.cancel()
	_missed_slots(id, state, maxf(state.duration_seconds, now - state.started))
	_finish(id, state, "duration")
	return true


func _sample(id: String, state: Dictionary, request: Request) -> void:
	var checked := await _capture(state.scope, "normal", request)
	if not watches.has(id) or request.is_cancelled() or _expired(id, state, watch_clock.call()):
		return
	if not checked.has("error"):
		var doc: Dictionary = checked.result.doc
		var context := [doc.session_id, doc.desktop_id]
		if state.context != null and state.context != context:
			_finish(id, state, "stale_session")
			return
		state.context = context
		if state.ticks.has(doc.tick):
			_gap(id, state, {"reason": "duplicate_tick", "tick": doc.tick})
		else:
			var sampled := await _run(Observation.sample.bind(doc), request)
			if not watches.has(id) or request.is_cancelled() or _expired(id, state, watch_clock.call()):
				return
			if sampled.has("error"):
				checked = sampled
			elif _append(id, state, sampled.result.row, sampled.result.cost):
				state.samples += 1
				state.ticks[doc.tick] = true
	if checked.has("error"):
		var code: String = checked.error.code
		_gap(id, state, {"at_seconds": float(watch_clock.call()) - state.started, "reason": code})
		if code not in ["capture_budget_exceeded", "capture_busy", "timeout"]:
			_finish(id, state, code)
	state.inflight = null
	if state.samples + state.missed >= state.max_samples:
		_finish(id, state, "sample_limit")



func pump() -> void:
	if closed:
		return
	jobs.pump()
	var now := History.now()
	if now >= next_sweep:
		history.sweep()
		next_sweep = now + 1.0
	now = watch_clock.call()
	for id in watches.keys():
		var state: Dictionary = watches[id]
		if _expired(id, state, now) or state.inflight != null:
			continue
		var elapsed: float = now - state.started
		if elapsed < (state.samples + state.missed) * state.interval_seconds:
			continue
		_missed_slots(id, state, elapsed)
		if state.samples + state.missed >= state.max_samples:
			_finish(id, state, "sample_limit")
		if not watches.has(id):
			continue
		var request := Request.new(state.owner)
		state.inflight = request
		_sample(id, state, request)


func _drop(id: String) -> void:
	if watches.has(id):
		if watches[id].inflight != null:
			watches[id].inflight.cancel()
		watches.erase(id)
	history.drop(id)


func discard_delivery(delivery: Dictionary) -> void:
	for handle in delivery.get("pending", []):
		_drop(handle)
	delivery.erase("pending")


func cancel_request(owner: String, id: Variant) -> void:
	for request in requests:
		if request.owner == owner and request.id == id:
			request.cancel()
			for handle in request.pending:
				_drop(handle)


func close_owner(owner: String) -> void:
	for request in requests:
		if request.owner == owner:
			request.cancel()
	for id in watches.keys():
		if watches[id].owner == owner:
			_drop(id)
	history.drop_owner(owner)


func close() -> void:
	closed = true
	for request in requests:
		request.cancel()
	for id in watches.keys():
		_drop(id)
	jobs.close()
	for id in history.entries.keys():
		history.drop(id)
