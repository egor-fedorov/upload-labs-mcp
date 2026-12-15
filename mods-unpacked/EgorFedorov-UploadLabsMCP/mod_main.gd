extends Node

const JsonSize := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_size.gd")
const MOD_MANIFEST := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/manifest.json"
const Graph := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/graph.gd")
const Pager := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/pager.gd")
const CaptureClock := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/capture_clock.gd")
const CaptureModel := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/capture_model.gd")
const CaptureQueue := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/capture_queue.gd")
const SettingsPanel := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/ui/settings_panel.tscn")
const Http := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/http.gd")
const RPC := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/rpc.gd")
const Analytics := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/service.gd")
const Discovery := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/discovery.gd")
const Local := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/local.gd")
const SETTINGS_FILE := "user://upload-labs-mcp.json"
const PREFERENCES := "TabContainer/Preferences/MarginContainer/SettingsContainer"
const PROTOCOL := "upload-labs/1"
const DEFAULT_PORT := 37689
const MAX_CLIENTS := 8
const IDLE_MS := 5000
const REQUEST_LIMIT := 4096
const WRITE_CHUNK := 256 * 1024
const CAPTURE_BYTES := 8 * 1024 * 1024

class Encoding:
	var envelope: Dictionary
	var task := -1
	var reply := PackedByteArray()
	func oversized(message: String) -> PackedByteArray:
		return (JSON.stringify({"protocol": PROTOCOL, "error": {"code": "snapshot_too_large",
			"message": message + " Narrow the capture scope."}}) + "\n").to_utf8_buffer()

	func encode() -> void:
		var start := Time.get_ticks_usec()
		if not JsonSize.fits(envelope.result, CAPTURE_BYTES):
			reply = oversized("The frozen graph exceeds 8 MiB before serialization.")
			return
		var frozen := JSON.stringify(envelope.result, "", false, true)
		var elapsed := Time.get_ticks_usec() - start
		# Append timing after serialization so the large graph is encoded only once.
		reply = ('{"protocol":"%s","result":' % PROTOCOL + frozen.left(-1)
			+ ',"serialize_us":%d}}\n' % elapsed).to_utf8_buffer()
		if reply.size() > CAPTURE_BYTES:
			reply = oversized("The encoded reply including its envelope exceeds 8 MiB.")

class Client:
	var capture: CaptureQueue.Request
	var http: Http
	var peer: StreamPeerTCP
	var request := PackedByteArray()
	var reply := PackedByteArray()
	var sent := 0
	var accepted := Time.get_ticks_msec()
	var last_activity := accepted
	var encoding: Encoding

	func _init(connection: StreamPeerTCP) -> void:
		peer = connection

var pager := Pager.new()
var clock := CaptureClock.new()
var encodings: Array[Encoding] = []
var captures := CaptureQueue.new()
var native_waiters := 0
var rpc: RPC
var last_request_ms := -1
var mod_version: String
var listener := TCPServer.new()
var clients: Array[Client] = []
var port := DEFAULT_PORT
var startup_error := ""


func _ready() -> void:
	clock.post_tick.connect(_capture_waiting)
	mod_version = JSON.parse_string(FileAccess.get_file_as_string(MOD_MANIFEST))["version_number"]
	process_mode = Node.PROCESS_MODE_ALWAYS
	set_process(false)
	get_tree().node_added.connect(_on_node_added)
	for node in get_tree().root.find_children("SettingsContainer", "VBoxContainer", true, false):
		_on_node_added(node)
	var initial := OS.get_environment("UPLOAD_LABS_MCP_PORT")
	if initial.is_valid_int() and initial.to_int() >= 1 and initial.to_int() <= 65535:
		port = initial.to_int()
	if not FileAccess.file_exists(SETTINGS_FILE):
		return
	var settings := Discovery.read_settings(SETTINGS_FILE)
	if not settings.has("port"):
		startup_error = "Saved MCP settings could not be read. Apply settings to replace them."
		push_warning(startup_error)
		return
	port = settings.port
	if settings.enabled:
		startup_error = _configure(true, port, false)
		if not startup_error.is_empty():
			push_warning(startup_error)


func _save_settings(enabled: bool, new_port: int) -> Error:
	var temporary := SETTINGS_FILE + ".%d.tmp" % OS.get_process_id()
	var file := FileAccess.open(temporary, FileAccess.WRITE)
	if file == null:
		return FileAccess.get_open_error()
	var saved := file.store_string(JSON.stringify({"enabled": enabled, "port": new_port}))
	file.flush()
	var error := file.get_error()
	file.close()
	if saved and error == OK:
		error = DirAccess.rename_absolute(temporary, SETTINGS_FILE)
	elif error == OK:
		error = ERR_FILE_CANT_WRITE
	if error != OK:
		DirAccess.remove_absolute(temporary)
	return error


func _configure(enabled: bool, new_port: int, persist: bool = true) -> String:
	var next_listener: TCPServer
	if enabled and (not listener.is_listening() or port != new_port):
		next_listener = TCPServer.new()
		var error := next_listener.listen(new_port, "127.0.0.1")
		if error != OK:
			return "Cannot listen on port %d (%s)." % [new_port, error_string(error)]
	if persist:
		var error := _save_settings(enabled, new_port)
		if error != OK:
			if next_listener:
				next_listener.stop()
			return "Could not save MCP settings (%s)." % error_string(error)
	if not enabled or next_listener:
		_stop_listening()
	if next_listener:
		listener = next_listener
		var analytics := Analytics.new()
		analytics.configure(_native_live, ProjectSettings.globalize_path("user://upload-labs-mcp/archives-v2"), Local.legacy_dirs())
		rpc = RPC.new()
		rpc.configure(analytics, _native_live)
		rpc.abandoned_scan.connect(pager.discard)
		print("UploadLabsMCP: listening on 127.0.0.1:%d" % new_port)
	port = new_port
	set_process(enabled)
	startup_error = ""
	return ""


func _on_node_added(node: Node) -> void:
	if node is VBoxContainer and node.name == &"SettingsContainer":
		var tab := node.get_node_or_null("../../../..")
		if tab != null and tab.get_node_or_null(PREFERENCES) == node:
			_attach_panel.call_deferred(node)


func _attach_panel(container) -> void:
	if not is_instance_valid(container) or container.has_node("MCPServerSettings"):
		return
	var panel = SettingsPanel.instantiate()
	container.add_child(panel)
	panel.settings_requested.connect(_apply_panel.bind(panel))
	panel.refresh_requested.connect(_refresh_panel.bind(panel))
	panel.activity_requested.connect(func(): panel.show_activity(last_request_ms))
	panel.configure(mod_version, SETTINGS_FILE)
	var links := container.get_node_or_null("Links") as Node
	if links:
		container.move_child(panel, links.get_index())
	_refresh_panel(panel)


func _refresh_panel(panel: Node) -> void:
	panel.show_settings(listener.is_listening(), port, startup_error)
	panel.show_activity(last_request_ms)


func _apply_panel(enabled: bool, new_port: int, panel: Node) -> void:
	var message := _configure(enabled, new_port)
	panel.show_settings(listener.is_listening(), port, message)
	panel.show_activity(last_request_ms)


func _process(_delta: float) -> void:
	if clients.size() < MAX_CLIENTS and listener.is_connection_available():
		var peer := listener.take_connection()
		if peer != null:
			clients.append(Client.new(peer))
	var now := Time.get_ticks_msec()
	clock.sync(get_tree())
	pager.maintain(get_tree(), now, clock.generation)
	clock.advance_index()
	captures.deliver(now, clock.desktop_id)
	if rpc:
		rpc.pump()
	for i in range(encodings.size() - 1, -1, -1):
		var work := encodings[i]
		if WorkerThreadPool.is_task_completed(work.task):
			WorkerThreadPool.wait_for_task_completion(work.task)
			work.task = -1
			work.envelope = {}
			encodings.remove_at(i)
	for i in range(clients.size() - 1, -1, -1):
		var client := clients[i]
		var timeout := 10000 if client.http and client.http.pending else IDLE_MS
		if now - client.last_activity > timeout or not _service(client, now):
			if client.capture:
				captures.discard(client.capture)
				client.capture = null
			if client.http:
				client.http.finish(rpc, not client.reply.is_empty() and client.sent == client.reply.size())
			client.peer.disconnect_from_host()
			clients.remove_at(i)


func _service(client: Client, now: int) -> bool:
	var peer := client.peer
	if peer.poll() != OK or peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		return false
	if client.http and client.http.pending:
		return true
	if client.http and client.http.delivery.cancelled:
		if client.sent > 0:
			return false
		client.reply = client.http.cancelled_response()
	if client.encoding:
		if client.encoding.task != -1:
			return true
		client.reply = client.encoding.reply
		client.encoding = null
	elif client.capture:
		return true
	if client.reply.is_empty():
		if now - client.accepted > IDLE_MS:
			return false
		var limit := Http.LIMIT if client.http or client.request.is_empty() else REQUEST_LIMIT
		var available := mini(peer.get_available_bytes(), limit + 1 - client.request.size())
		if available <= 0:
			return true
		var read := peer.get_partial_data(available)
		if read[0] != OK:
			return false
		client.request.append_array(read[1])
		client.last_activity = now
		if client.http == null and client.request[0] >= 65 and client.request[0] <= 90:
			client.http = Http.new()
		if client.http:
			var parsed := client.http.read(client.request, port)
			if parsed.has("response"):
				client.reply = parsed.response
			elif parsed.has("body"):
				last_request_ms = now
				client.http.serve(rpc, parsed.body, client)
				return true
			else:
				return true
		else:
			if not _legacy_input(client, now):
				return true

	# A partial write lets a slow reader resume next frame without blocking the desktop.
	var chunk := client.reply.slice(client.sent, client.sent + WRITE_CHUNK)
	var written := peer.put_partial_data(chunk)
	if written[0] != OK:
		return false
	if written[1] > 0:
		client.last_activity = now
		client.sent += written[1]
	return client.sent < client.reply.size()


func _legacy_input(client: Client, now: int) -> bool:
	var end := client.request.find(10)
	var response: Dictionary
	if client.request.size() > REQUEST_LIMIT:
		response = _error("bad_request", "Request exceeds the size limit.")
	elif end >= 0:
		response = _dispatch(client.request.slice(0, end).get_string_from_utf8(), client)
		if response.get("error", {}).get("code", "") not in ["bad_request", "unknown_method", "protocol_mismatch"]:
			last_request_ms = now
		if response.is_empty():
			return false
	else:
		return false
	_reply(client, response)
	return true


func _reply(client: Client, response: Dictionary) -> void:
	var envelope := response.duplicate()
	envelope.protocol = PROTOCOL
	client.reply = (JSON.stringify(envelope, "", false, true) + "\n").to_utf8_buffer()


func _capture_waiting() -> void:
	if encodings.size() < 2:
		captures.capture_waiting(clock, get_tree())


func _encode_capture(response: Dictionary, client: Client) -> void:
	client.capture = null
	if response.has("error"):
		_reply(client, response)
		return
	# All raw clients in the batch share the same frozen envelope and encoding.
	for work in encodings:
		if is_same(response, work.envelope):
			client.encoding = work
			return
	var work := Encoding.new()
	work.envelope = response
	work.task = WorkerThreadPool.add_task(work.encode)
	encodings.append(work)
	client.encoding = work


func _native_live(method: String, params: Dictionary, cancellation: RefCounted = null) -> Dictionary:
	var request := params.duplicate()
	request.method = method
	if method != "capture_snapshot":
		return _handle(request)
	if native_waiters >= MAX_CLIENTS:
		return _error("capture_busy", "Too many pending snapshot requests.")
	var ticket := CaptureQueue.Request.new()
	ticket.cancellation = cancellation
	clock.sync(get_tree())
	var immediate := captures.enqueue(ticket, request, clock)
	if not immediate.is_empty():
		return immediate
	native_waiters += 1
	var response: Dictionary = await ticket.completed
	native_waiters -= 1
	return response


func _dispatch(line: String, client: Client = null) -> Dictionary:
	var json := JSON.new()
	if json.parse(line) != OK or not json.data is Dictionary:
		return _error("bad_request", "Expected a JSON object.")
	var request: Dictionary = json.data
	if request.get("protocol") != PROTOCOL:
		return _error("protocol_mismatch", "Unsupported Upload Labs bridge protocol.")
	if request.get("method") == "capture_snapshot":
		if client == null:
			return _error("consistency_unavailable", "Schedule capture at the next simulation tick.")
		clock.sync(get_tree())
		var ticket := CaptureQueue.Request.new()
		var immediate := captures.enqueue(ticket, request, clock)
		if immediate.is_empty():
			client.capture = ticket
			ticket.completed.connect(_encode_capture.bind(client), CONNECT_ONE_SHOT)
		return immediate
	return _handle(request)


func _handle(request: Dictionary) -> Dictionary:
	var windows: Node = Graph.active_windows(get_tree())
	match request.get("method"):
		"get_status":
			clock.sync(get_tree())
			var issue := clock.post_tick_issue()
			return {"result": {
				"status": "loading" if windows == null else "ready",
				"mod_version": mod_version,
				"supports_graph_filters": true,
				"supports_graph_ports": true,
				"supports_graph_pages": true,
				"supports_snapshots": issue.is_empty(),
				"schema_version": 1, "session_id": clock.session_id, "desktop_id": clock.desktop_id,
				"adapter_state": issue.get("code", "ready"),
				"adapter_message": issue.get("message"),
				"expected_game_version": CaptureClock.VERSION,
				"capabilities": {"post_tick_snapshot": issue.is_empty(), "resource_catalog": true},
				"game_version": ProjectSettings.get_setting("application/config/version", ""),
			}}
		"get_resource_info":
			return CaptureModel.resource_info(get_tree().root.get_node_or_null("Data"), request.get("resource_id"))
		"get_graph_page":
			clock.sync(get_tree())
			pager.maintain(get_tree(), Time.get_ticks_msec(), clock.generation)
			return pager.page(null if clock.reboot_desktop >= 0 else windows, request)
		"get_graph", "get_node", "list_groups", "get_filtered_graph", "get_detailed_graph":
			if windows == null:
				return _error("scene_loading", "The game desktop is not ready yet.")
			if request.method == "get_graph":
				return {"result": Graph.snapshot(windows, Graph.registry(windows))}
			if request.method == "list_groups":
				return {"result": Graph.list_groups(windows, Graph.registry(windows))}
			if request.method in ["get_filtered_graph", "get_detailed_graph"]:
				return Graph.filtered_graph(windows, Graph.registry(windows), request,
					request.method == "get_detailed_graph")
			var node_id = request.get("node_id")
			if not node_id is String or node_id.is_empty():
				return _error("bad_request", "Expected a node_id from get_graph.")
			var node := Graph.find_node(windows, node_id)
			if node.is_empty():
				return _error("node_not_found", "The node no longer exists. Refresh get_graph.")
			return {"result": node}
		_:
			return _error("unknown_method", "Unknown bridge method.")


func _error(code: String, message: String) -> Dictionary:
	return {"error": {"code": code, "message": message}}


func _exit_tree() -> void:
	_stop_listening()


func _stop_listening() -> void:
	last_request_ms = -1
	listener.stop()
	for client in clients:
		if client.http:
			client.http.finish(rpc, false)
	captures.close()
	if rpc:
		rpc.close()
		rpc = null
	pager.clear()
	clock.clear()
	for work in encodings:
		WorkerThreadPool.wait_for_task_completion(work.task)
	encodings.clear()
	for client in clients:
		client.peer.disconnect_from_host()
	clients.clear()
