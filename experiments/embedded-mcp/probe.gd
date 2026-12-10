extends Node
## Test mod for disposable profiles. The release ZIP does not include this script.

const MOD_PATH := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/"
const MARKER := "user://embedded-mcp-probe.json"
const PORT_FILE := "user://embedded-mcp-probe.port"
const ARCHIVE := "user://embedded-mcp-snapshot.json"
const MODERN := "2026-07-28"
const TOOL_NAMES := ["get_status", "list_groups", "probe_capture"]
const MAX_REQUEST := 16384

var graph: Script
var capture_model: Script
var adapter: Node
var scope := {}
var server := TCPServer.new()
var peers: Array[Dictionary] = []
var pending := {}
var previous := {}

func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	if not FileAccess.file_exists(MARKER):
		set_process(false)
		return
	# The rehearsal can run against the subscribed 0.1.0 ZIP or the checkout.
	var layout := MOD_PATH + "game/" if ResourceLoader.exists(MOD_PATH + "game/graph.gd") else MOD_PATH
	graph = load(layout + "graph.gd")
	capture_model = load(layout + "capture_model.gd")
	scope = capture_model.scope_of(JSON.parse_string(FileAccess.get_file_as_string(MARKER)))

func _process(_delta: float) -> void:
	if not is_instance_valid(adapter):
		# In the packaged game the Mod Loader owns the unmodified production node.
		var loader := get_node_or_null("/root/ModLoader")
		if loader != null:
			for child in loader.get_children():
				if child.get_script() != null and child.get_script().resource_path.trim_suffix("c") == MOD_PATH + "mod_main.gd":
					adapter = child
					break
		return
	if not adapter.listener.is_listening():
		if server.is_listening():
			server.stop()
			for state in peers:
				state.peer.disconnect_from_host()
			peers.clear()
			pending.clear()
			previous.clear()
			DirAccess.remove_absolute(ProjectSettings.globalize_path(PORT_FILE))
		return
	if not server.is_listening():
		if server.listen(0, "127.0.0.1") != OK:
			push_error("Cannot start the test listener.")
			set_process(false)
			return
		if not adapter.clock.post_tick.is_connected(_capture):
			adapter.clock.post_tick.connect(_capture)
		var output := FileAccess.open(PORT_FILE, FileAccess.WRITE)
		output.store_line(str(server.get_local_port()))
		output.close()
	if peers.size() < 4 and server.is_connection_available():
		peers.append({"peer": server.take_connection(), "bytes": PackedByteArray(),
			"reply": PackedByteArray(), "sent": 0, "deadline": Time.get_ticks_msec() + 3000})
	for i in range(peers.size() - 1, -1, -1):
		var state := peers[i]
		if not _poll(state):
			if is_same(state, pending):
				pending = {}
			state.peer.disconnect_from_host()
			peers.remove_at(i)

func _poll(state: Dictionary) -> bool:
	var peer: StreamPeerTCP = state.peer
	if peer.poll() != OK or peer.get_status() != StreamPeerTCP.STATUS_CONNECTED or Time.get_ticks_msec() > state.deadline:
		return false
	if state.has("frozen"):
		var result: Dictionary = state.frozen
		state.erase("frozen")
		if result.has("result"):
			result = _summarize(result.result)
		_tool_result(state, result)
	if state.reply.is_empty():
		if is_same(pending, state):
			return true
		var available := mini(peer.get_available_bytes(), MAX_REQUEST + 1 - state.bytes.size())
		if available > 0:
			var read := peer.get_partial_data(available)
			if read[0] != OK:
				return false
			state.bytes.append_array(read[1])
			if state.bytes.size() > MAX_REQUEST:
				_http(state, 413)
			else:
				_request(state)
	if state.reply.is_empty():
		return true
	var written := peer.put_partial_data(state.reply.slice(state.sent, state.sent + 16384))
	if written[0] != OK:
		return false
	state.sent += written[1]
	return state.sent < state.reply.size()

func _request(state: Dictionary) -> void:
	var raw: PackedByteArray = state.bytes
	# All valid header bytes are ASCII, so this offset is also the byte boundary.
	var boundary := raw.get_string_from_ascii().find("\r\n\r\n")
	if boundary < 0:
		return
	var lines := raw.slice(0, boundary).get_string_from_ascii().split("\r\n")
	var headers := {}
	for i in range(1, lines.size()):
		var colon := lines[i].find(":")
		var key := lines[i].left(colon).strip_edges().to_lower()
		if colon <= 0 or headers.has(key):
			_http(state, 400)
			return
		headers[key] = lines[i].substr(colon + 1).strip_edges()
	var host := "127.0.0.1:%d" % server.get_local_port()
	if headers.get("host") != host or headers.get("origin", "http://" + host) != "http://" + host:
		_http(state, 403)
		return
	if lines[0] != "POST /mcp HTTP/1.1":
		_http(state, 405)
		return
	var size: String = headers.get("content-length", "")
	if not size.is_valid_int() or size.to_int() < 0 or size.to_int() > MAX_REQUEST or headers.has("transfer-encoding"):
		_http(state, 400)
		return
	if raw.size() - boundary - 4 < size.to_int():
		return
	var message = JSON.parse_string(raw.slice(boundary + 4).get_string_from_utf8())
	if raw.size() - boundary - 4 != size.to_int() or not message is Dictionary or message.get("jsonrpc") != "2.0":
		_http(state, 400)
		return
	var id = message.get("id")
	if id is float and id == floor(id) and absf(id) <= 9007199254740991.0:
		id = int(id)
	if message.has("id") and not (id is String or id is int):
		_http(state, 400)
		return
	state.id = id
	var params = message.get("params", {})
	if not params is Dictionary or not params.get("_meta", {}) is Dictionary:
		_rpc_error(state, -32602, "Expected params object")
		return
	state.modern = params.get("_meta", {}).get("io.modelcontextprotocol/protocolVersion") == MODERN
	match message.get("method"):
		"server/discover":
			_ok(state, {"supportedVersions": [MODERN, "2025-11-25", "2025-03-26"], "capabilities": {"tools": {}}})
		"initialize":
			var requested = params.get("protocolVersion")
			_ok(state, {"protocolVersion": requested if requested in ["2025-03-26", "2025-11-25"] else "2025-11-25",
				"capabilities": {"tools": {}}, "serverInfo": {"name": "Upload Labs feasibility probe", "version": "0.1.0"}})
		"notifications/initialized":
			_http(state, 202)
		"tools/list":
			var entries := []
			for name_ in TOOL_NAMES:
				entries.append({"name": name_, "description": "Feasibility probe for " + name_,
					"inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}})
			_ok(state, {"tools": entries})
		"tools/call":
			if params.get("name") not in TOOL_NAMES or params.get("arguments", {}) != {}:
				_rpc_error(state, -32602, "Unknown tool or unsupported arguments")
			elif params.name == "probe_capture":
				var issue: Dictionary = adapter.clock.issue()
				if not issue.is_empty():
					_tool_result(state, {"error": issue})
				elif not pending.is_empty():
					_tool_result(state, {"error": {"code": "busy"}})
				else:
					state.desktop = adapter.clock.desktop_id
					pending = state
			else:
				var result: Dictionary = adapter._dispatch(JSON.stringify({"protocol": adapter.PROTOCOL, "method": params.name}))
				if params.name == "get_status" and result.has("result"):
					result.result.server_version = adapter.mod_version
				_tool_result(state, result)
		_:
			_rpc_error(state, -32601, "Method not found")

func _capture() -> void:
	if pending.is_empty():
		return
	var state := pending
	pending = {}
	var start := Time.get_ticks_usec()
	var issue: Dictionary = adapter.clock.post_tick_issue()
	if adapter.clock.desktop_id != state.desktop:
		state.frozen = {"error": {"code": "stale_session"}}
	elif not issue.is_empty():
		state.frozen = {"error": issue}
	else:
		state.frozen = capture_model.new().capture(graph.active_windows(get_tree()), scope, "normal",
			adapter.clock.stamp(), adapter.clock.frames(), start)

func _summarize(doc: Dictionary) -> Dictionary:
	# Runs after the timer callback. Fixed test path and small, controlled graphs only.
	var started := Time.get_ticks_usec()
	var blob := JSON.stringify(doc, "", false, true)
	var file := FileAccess.open(ARCHIVE, FileAccess.WRITE)
	if file == null:
		return {"error": {"code": "archive_io"}}
	file.store_string(blob)
	file.close()
	var edges := {}
	for wire in doc.connections:
		edges[JSON.stringify([wire.from.node_id, wire.from.port_id, wire.to.node_id, wire.to.port_id])] = wire
	var removed = null
	if previous.get("session_id") == doc.session_id and previous.get("desktop_id") == doc.desktop_id:
		removed = []
		for key in previous.edges:
			if not edges.has(key):
				removed.append(previous.edges[key])
	previous = {"session_id": doc.session_id, "desktop_id": doc.desktop_id, "edges": edges}
	return {"result": {"tick": doc.tick, "phase": doc.phase, "capture_us": doc.capture_us,
		"summary_us": Time.get_ticks_usec() - started,
		"selected": doc.nodes.size() - doc.external_node_ids.size(), "connections": edges.size(), "removed": removed}}

func _tool_result(state: Dictionary, result: Dictionary) -> void:
	var content: Dictionary = result if result.has("error") else result.result
	_ok(state, {"isError": result.has("error"), "structuredContent": content,
		"content": [{"type": "text", "text": JSON.stringify(content)}]})

func _ok(state: Dictionary, result: Dictionary) -> void:
	if state.modern:
		result.merge({"resultType": "complete", "ttlMs": 0, "cacheScope": "private"})
	_http(state, 200, {"jsonrpc": "2.0", "id": state.id, "result": result})

func _rpc_error(state: Dictionary, code: int, message: String) -> void:
	_http(state, 200, {"jsonrpc": "2.0", "id": state.id, "error": {"code": code, "message": message}})

func _http(state: Dictionary, status: int, message := {}) -> void:
	var body := JSON.stringify(message).to_utf8_buffer() if not message.is_empty() else PackedByteArray()
	var reasons := {200: "OK", 202: "Accepted", 400: "Bad Request", 403: "Forbidden",
		405: "Method Not Allowed", 413: "Content Too Large"}
	var header := "HTTP/1.1 %d %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
	state.reply = (header % [status, reasons[status], body.size()]).to_ascii_buffer()
	state.reply.append_array(body)
