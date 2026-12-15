extends RefCounted
## Raw bridge transport for the standalone host. All sockets are polled; archives
## and MCP discovery remain usable when the game is stopped.

const Local := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/local.gd")
const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const CONNECT_MS := 2000
const REQUEST_MS := 8000
var tree: SceneTree
var jobs: RefCounted
var path: String
var closed := false

func read(method: String, params: Dictionary, cancellation: RefCounted = null) -> Dictionary:
	var config = await jobs.run(Local.connection.bind(path))
	if config == null:
		return Local.problem("capture_busy", "The connection worker is busy.", "connection")
	if config.has("error"):
		return config
	var request := params.duplicate()
	request.merge({"protocol": "upload-labs/1", "method": method}, true)
	var body := (JSON.stringify(request, "", false, true) + "\n").to_utf8_buffer()
	if body.size() > 4096:
		return Local.problem("bad_request", "Select fewer IDs to fit the 4096-byte bridge request.", "input")
	var peer := StreamPeerTCP.new()
	var result := await _exchange(peer, config.port, body, cancellation)
	peer.disconnect_from_host()
	if result.has("error"):
		return result
	var parsed = await jobs.run(Wire.parse_bytes.bind(result.bytes))
	if parsed == null:
		return Local.problem("capture_busy", "The response worker is busy.", "connection")
	var raw = parsed.get("result")
	if not raw is Dictionary or raw.get("protocol") != "upload-labs/1":
		return Local.problem("protocol_mismatch", "Check the selected port and installed bridge.", "connection")
	if raw.get("error") is Dictionary:
		if raw.error.get("code") == "unknown_method":
			return Local.problem("upgrade_required", "The bridge lacks %s. Update the mod and prepare the local client from the same build." % method, "bridge")
		if not raw.error.get("code") is String or not raw.error.get("message") is String:
			return Local.problem("invalid_reply", "Invalid bridge error.", "bridge")
		return {"error": raw.error}
	if not raw.get("result") is Dictionary:
		return Local.problem("invalid_reply", "Missing game result object.", "bridge")
	if method in ["get_node", "get_resource_info"] and raw.result.get("id") != params.get("node_id", params.get("resource_id")):
		return Local.problem("adapter_incompatible", "The game returned a different object identity.", "bridge")
	return {"result": raw.result}

func _exchange(peer: StreamPeerTCP, port: int, body: PackedByteArray, cancellation: RefCounted) -> Dictionary:
	var sent := 0
	var started := Time.get_ticks_msec()
	var data := PackedByteArray()
	if peer.connect_to_host("127.0.0.1", port) != OK:
		return Local.problem("not_listening", "Start Upload Labs and check the listening port.", "connection")
	while not closed:
		if cancellation and cancellation.is_cancelled():
			return Local.problem("cancelled", "Request cancelled.", "connection")
		peer.poll()
		var status := peer.get_status()
		var elapsed := Time.get_ticks_msec() - started
		# A closed loopback port can stay CONNECTING on Windows. Only a
		# connected peer can time out while processing a game request.
		if status == StreamPeerTCP.STATUS_CONNECTING:
			if elapsed >= CONNECT_MS:
				return Local.problem("not_listening", "No local connection. Start Upload Labs and check the listening port.", "connection")
			await tree.process_frame
			continue
		if status == StreamPeerTCP.STATUS_CONNECTED:
			if elapsed >= REQUEST_MS:
				return Local.problem("timeout", "The game did not complete the request.", "connection")
			if sent < body.size():
				var write := peer.put_partial_data(body.slice(sent))
				if write[0] != OK:
					break
				sent += write[1]
			var count := mini(peer.get_available_bytes(), 262144)
			if count > 0:
				if data.size() + count > Wire.MAX_BYTES:
					return Local.problem("response_too_large", "Narrow the selected game scope.", "connection")
				var chunk := peer.get_partial_data(count)
				if chunk[0] != OK:
					break
				var previous := data.size()
				data.append_array(chunk[1])
				var end := data.find(10, previous)
				if end >= 0:
					return {"bytes": data.slice(0, end)}
		else:
			return Local.problem("not_listening" if sent == 0 else "connection_lost", "Check the running game and its MCP port.", "connection")
		await tree.process_frame
	return Local.problem("connection_lost", "The game connection closed during the request.", "connection")
