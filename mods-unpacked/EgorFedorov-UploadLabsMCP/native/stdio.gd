class_name FactoryAnalyzerCLI
extends SceneTree
## Entry point of the bundled native export. Stdout carries only MCP frames,
## or the requested doctor/version output.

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
var stopping := false
var active := 0
var is_doctor := false
var json_report := false
var initialized := false
var settings := ""
var archives := ""

func _initialize() -> void:
	Engine.max_fps = 120
	var args := OS.get_cmdline_user_args()
	var i := 0
	while i < args.size():
		match args[i]:
			"doctor":
				is_doctor = true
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
				quit()
				return
			"stdio":
				pass
			_:
				_usage()
				return
		i += 1
	settings = Local.settings_path(settings)
	if archives.is_empty():
		archives = settings.get_base_dir().path_join("upload-labs-mcp/archives-v2")
	bridge.tree = self
	bridge.path = settings
	bridge.jobs = rpc.jobs
	var service := Analytics.new()
	service.configure(bridge.read, archives, Local.legacy_dirs())
	rpc.configure(service, bridge.read)
	initialized = true
	if is_doctor:
		_doctor.call_deferred()
	elif reader.start(_read_lines) != OK:
		printerr("Cannot start the stdio reader.")
		quit(2)

func _usage() -> void:
	printerr("Usage: upload-labs-mcp [--settings FILE] [--archives DIR] [stdio | doctor [--json] | --version]")
	quit(2)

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

func _process(_delta: float) -> bool:
	if not initialized:
		return false
	rpc.pump()
	if is_doctor:
		return false
	mutex.lock()
	var lines: Array = inbox.slice(0, maxi(0, 8 - active))
	for _line in lines:
		inbox.pop_front()
	var finished := eof and inbox.is_empty()
	mutex.unlock()
	for line in lines:
		_answer(line)
	if finished and active == 0:
		quit()
	return false

func _answer(bytes: PackedByteArray) -> void:
	active += 1
	var parsed := Wire.parse_bytes(bytes)
	var payload: Dictionary
	if parsed.has("error"):
		payload = RPC.failure(null, -32700, "Invalid JSON or stdio frame exceeds 64 KiB.")
	else:
		payload = await rpc.handle(parsed.result, OWNER, _progress)
	if not payload.is_empty():
		print(JSON.stringify(payload, "", false, true))
	active -= 1

func _progress(token: Variant, n: int, message: String) -> void:
	print(JSON.stringify({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
		"progressToken": token, "progress": n, "total": 1, "message": message}}))

func _doctor() -> void:
	var conn := Local.connection(settings)
	var reply := await bridge.read("get_status", {})
	var report := {"server_version": RPC.VERSION, "runtime": Engine.get_version_info().string,
		"settings_file": settings, "archive_dir": archives, "host": "127.0.0.1", "port": conn.get("port"),
		"endpoint": "http://127.0.0.1:%d/mcp" % conn.port if conn.has("port") else null}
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
	if json_report:
		print(JSON.stringify(report))
	else:
		print("Upload Labs MCP %s — %s\nSettings: %s\nEndpoint: %s\nArchives: %s\n%s" % [
			RPC.VERSION, report.code, settings, report.endpoint, archives, report.action])
	quit(0 if report.code == "ready" else 1)

func _finalize() -> void:
	mutex.lock()
	stopping = true
	mutex.unlock()
	bridge.closed = true
	if initialized:
		rpc.service.close_owner(OWNER)
		rpc.close()
	if reader.is_started():
		reader.wait_to_finish()
