extends Node

const Graph := preload("res://mods-unpacked/Egorf-UploadLabsMCP/graph.gd")
const PROTOCOL := "upload-labs/1"
const DEFAULT_PORT := 37689
const MAX_CLIENTS := 8
const IDLE_MS := 5000
const REQUEST_LIMIT := 4096
const WRITE_CHUNK := 256 * 1024

class Client:
	var peer: StreamPeerTCP
	var request := PackedByteArray()
	var reply := PackedByteArray()
	var sent := 0
	var last_activity := Time.get_ticks_msec()

	func _init(connection: StreamPeerTCP) -> void:
		peer = connection

var listener := TCPServer.new()
var clients: Array[Client] = []


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	var port := DEFAULT_PORT
	if OS.has_environment("UPLOAD_LABS_MCP_PORT"):
		var configured := OS.get_environment("UPLOAD_LABS_MCP_PORT")
		if not configured.is_valid_int() or configured.to_int() < 1 or configured.to_int() > 65535:
			push_error("UploadLabsMCP: UPLOAD_LABS_MCP_PORT must be an integer from 1 to 65535.")
			set_process(false)
			return
		port = configured.to_int()
	var error := listener.listen(port, "127.0.0.1")
	if error != OK:
		push_error("UploadLabsMCP: cannot listen on 127.0.0.1:%d (%s)" % [port, error_string(error)])
		set_process(false)
		return
	print("UploadLabsMCP: listening on 127.0.0.1:%d" % port)


func _process(_delta: float) -> void:
	if clients.size() < MAX_CLIENTS and listener.is_connection_available():
		var peer := listener.take_connection()
		if peer != null:
			clients.append(Client.new(peer))
	var now := Time.get_ticks_msec()
	for i in range(clients.size() - 1, -1, -1):
		var client := clients[i]
		if now - client.last_activity > IDLE_MS or not _service(client, now):
			client.peer.disconnect_from_host()
			clients.remove_at(i)


func _service(client: Client, now: int) -> bool:
	var peer := client.peer
	if peer.poll() != OK or peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		return false
	if client.reply.is_empty():
		var available := mini(peer.get_available_bytes(), REQUEST_LIMIT + 1 - client.request.size())
		if available <= 0:
			return true
		var read := peer.get_partial_data(available)
		if read[0] != OK:
			return false
		client.request.append_array(read[1])
		client.last_activity = now
		var end := client.request.find(10)
		var response: Dictionary
		if client.request.size() > REQUEST_LIMIT:
			response = _error("bad_request", "Request exceeds the size limit.")
		elif end >= 0:
			response = _dispatch(client.request.slice(0, end).get_string_from_utf8())
		else:
			return true
		response["protocol"] = PROTOCOL
		client.reply = (JSON.stringify(response, "", false, true) + "\n").to_utf8_buffer()

	# A partial write lets a slow reader resume next frame without blocking the desktop.
	var chunk := client.reply.slice(client.sent, client.sent + WRITE_CHUNK)
	var written := peer.put_partial_data(chunk)
	if written[0] != OK:
		return false
	if written[1] > 0:
		client.last_activity = now
		client.sent += written[1]
	return client.sent < client.reply.size()


func _dispatch(line: String) -> Dictionary:
	var json := JSON.new()
	if json.parse(line) != OK or not json.data is Dictionary:
		return _error("bad_request", "Expected a JSON object.")
	var request: Dictionary = json.data
	if request.get("protocol") != PROTOCOL:
		return _error("protocol_mismatch", "Unsupported Upload Labs bridge protocol.")
	var windows: Node = Graph.active_windows(get_tree())
	match request.get("method"):
		"get_status":
			return {"result": {
				"status": "loading" if windows == null else "ready",
				"game_version": ProjectSettings.get_setting("application/config/version", ""),
			}}
		"get_graph", "get_node":
			if windows == null:
				return _error("scene_loading", "The game desktop is not ready yet.")
			if request.method == "get_graph":
				return {"result": Graph.snapshot(windows)}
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
	listener.stop()
	for client in clients:
		client.peer.disconnect_from_host()
	clients.clear()
