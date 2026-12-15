extends RefCounted
## Entry point of the bundled native export. Stdout carries only MCP frames,
## or the requested doctor/version output.

const Store := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/client_store.gd")
const RPC := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/rpc.gd")
const Analytics := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/service.gd")
const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const Local := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/local.gd")
const Bridge := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/bridge_client.gd")
const MAX_LINE := 65536
const OWNER := "stdio"
var rpc := RPC.new()
var bridge := Bridge.new()
var reader := Thread.new()
var mutex := Mutex.new()
var inbox: Array[PackedByteArray] = []
var eof := false
var eof_deadline := 0
var stopping := false
var active := 0
var deliveries := {}
var is_doctor := false
var prune_client := false
var stdio_selected := false
var json_report := false
var initialized := false
var settings := ""
var archives := ""

var tree: SceneTree

func start(loop: SceneTree) -> void:
	tree = loop
	Engine.max_fps = 120
	var args := OS.get_cmdline_user_args()
	var i := 0
	while i < args.size():
		match args[i]:
			"doctor":
				is_doctor = true
			"--prune-client":
				prune_client = true
			"--json":
				json_report = true
			"--settings", "--archives":
				if i + 1 >= args.size():
					_usage()
					return
				if args[i] == "--settings":
					settings = args[i + 1]
				else:
					archives = args[i + 1]
				i += 1
			"--version":
				print("upload-labs-mcp " + RPC.VERSION)
				tree.quit()
				return
			"stdio":
				stdio_selected = true
			_:
				_usage()
				return
		i += 1
	if prune_client and (not is_doctor or stdio_selected):
		_usage()
		return
	if archives.is_empty():
		archives = Local.archive_path(settings)
	bridge.tree = tree
	bridge.path = settings
	bridge.jobs = rpc.jobs
	var service := Analytics.new()
	service.configure(bridge.read, archives, Local.legacy_dirs())
	rpc.configure(service, bridge.read)
	rpc.cancellation.connect(_cancel_delivery)
	initialized = true
	if is_doctor:
		_doctor.call_deferred()
	elif reader.start(_read_lines) != OK:
		printerr("Cannot start the stdio reader.")
		tree.quit(2)

func _usage() -> void:
	printerr("Usage: upload-labs-mcp [--settings FILE] [--archives DIR] [stdio | doctor [--json] [--prune-client] | --version]")
	tree.quit(2)

func _read_lines() -> void:
	var line := PackedByteArray()
	var too_long := false
	while true:
		var b := OS.read_buffer_from_stdin(1)
		if b.is_empty():
			mutex.lock()
			eof = true
			mutex.unlock()
			return
		if b[0] != 10:
			if line.size() < MAX_LINE:
				line.append(b[0])
			else:
				too_long = true
			continue
		while true:
			mutex.lock()
			if inbox.size() < 16:
				inbox.append(PackedByteArray() if too_long else line)
				mutex.unlock()
				break
			var stop := stopping
			mutex.unlock()
			if stop:
				return
			OS.delay_msec(2)
		line = PackedByteArray()
		too_long = false

func poll(_delta: float) -> bool:
	if not initialized:
		return false
	rpc.pump()
	if is_doctor:
		return false
	mutex.lock()
	var lines: Array = inbox.slice(0, 8)
	for _line in lines:
		inbox.pop_front()
	var finished := eof and inbox.is_empty()
	mutex.unlock()
	for line in lines:
		_answer(line)
	if finished:
		if active == 0:
			tree.quit()
		elif eof_deadline == 0:
			eof_deadline = Time.get_ticks_msec() + 200
		elif Time.get_ticks_msec() >= eof_deadline and not bridge.closed:
			bridge.closed = true
			rpc.service.close_owner(OWNER)
	return false

func _answer(bytes: PackedByteArray) -> void:
	active += 1
	var parsed := Wire.parse_bytes(bytes)
	var payload: Dictionary
	if parsed.has("error"):
		payload = RPC.failure(null, -32700, "Invalid JSON or stdio frame exceeds 64 KiB.")
	elif active > 8 and parsed.result is Dictionary and parsed.result.has("id"):
		payload = RPC.failure(parsed.result.get("id"), -32000, "Too many concurrent requests.")
	else:
		var msg = parsed.result
		var id = msg.get("id") if msg is Dictionary else null
		if id is int or id is String:
			if deliveries.has(id):
				payload = RPC.failure(id, -32600, "Request ID already in progress.")
			else:
				var delivery := {"cancelled": false}
				deliveries[id] = delivery
				payload = await rpc.handle(msg, OWNER, _progress.bind(delivery), delivery)
				deliveries.erase(id)
				if delivery.cancelled:
					rpc.discard_delivery(delivery)
					payload = {}
		else:
			payload = await rpc.handle(msg, OWNER)
	if not payload.is_empty():
		print(JSON.stringify(payload, "", false, true))
	active -= 1

func _cancel_delivery(owner: String, id: Variant) -> void:
	if owner == OWNER and deliveries.has(id):
		deliveries[id].cancelled = true


func _progress(token: Variant, n: int, message: String, delivery: Dictionary) -> void:
	if delivery.cancelled:
		return
	print(JSON.stringify({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
		"progressToken": token, "progress": n, "total": 1, "message": message}}))

func _doctor() -> void:
	var conn = await rpc.jobs.run(Local.resolve.bind(settings, true))
	if conn == null:
		printerr("Cannot inspect the local game installation.")
		tree.quit(1)
		return
	var report: Dictionary = conn.duplicate()
	report.erase("error")
	report.merge({"server_version": RPC.VERSION, "runtime": Engine.get_version_info().string,
		"archive_dir": archives, "host": "127.0.0.1",
		"endpoint": "http://127.0.0.1:%d/mcp" % conn.port if conn.get("port") != null else null})
	var reply := await bridge.read("get_status", {})
	if reply.has("error"):
		report.merge({"code": reply.error.code, "stage": reply.error.get("stage", "connection"), "action": reply.error.message})
	else:
		var game: Dictionary = reply.result
		report.game = game
		report.stage = "bridge"
		report.code = game.get("adapter_state", game.get("status", "invalid_reply"))
		report.action = game.get("adapter_message") if game.get("adapter_message") else "Connect your MCP client to the endpoint."
		if game.get("mod_version") != RPC.VERSION:
			report.code = "version_mismatch"
			report.action = "Prepare the local client again from the current mod."
		if report.code == "scene_loading":
			report.code = "loading"
			report.action = "Load a desktop and run doctor again."
	var lock_issue := Analytics.Archives.lock_issue(archives)
	if not lock_issue.is_empty():
		report.issues.append(lock_issue)
	var success: bool = report.code == "ready"
	if prune_client:
		report.prune_client = Store.prune()
		success = report.prune_client.error.is_empty()
		if not success:
			report.issues.append(report.prune_client.error)
	if json_report:
		print(JSON.stringify(report))
	else:
		print("Upload Labs MCP %s — %s\nSettings: %s\nEndpoint: %s\nArchives: %s\n%s" % [
			RPC.VERSION, report.code, report.settings_file, report.endpoint, archives, report.action])
		for install in report.installations:
			print("Game: %s (%s)" % [install.get("game_directory"), install.get("runtime")])
			for mod in install.get("mods", []):
				print("  %s: %s (%s)" % [mod.source, mod.path, mod.version])
		if prune_client:
			var stats: Dictionary = report.prune_client
			print("Client cleanup: %d packs and %d markers removed (%d bytes), %d versions kept, %d unmanaged files skipped." % [
				stats.packs_removed, stats.markers_removed, stats.bytes_removed, stats.retained, stats.skipped])
		for issue in report.issues:
			print("Note: " + issue)
	tree.quit(0 if success else 1)

func close() -> void:
	mutex.lock()
	stopping = true
	mutex.unlock()
	bridge.closed = true
	if initialized:
		rpc.service.close_owner(OWNER)
		rpc.close()
	if reader.is_started():
		reader.wait_to_finish()
