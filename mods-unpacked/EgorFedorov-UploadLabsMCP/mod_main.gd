extends Node

const MOD_MANIFEST := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/manifest.json"
const Graph := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/graph.gd")
const Pager := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/pager.gd")
const SettingsPanel := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/settings_panel.tscn")
const SETTINGS_FILE := "user://upload-labs-mcp.json"
const PREFERENCES := "TabContainer/Preferences/MarginContainer/SettingsContainer"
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

var pager := Pager.new()
var mod_version: String
var listener := TCPServer.new()
var clients: Array[Client] = []


var port := DEFAULT_PORT
var startup_error := ""


func _ready() -> void:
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
	var parser := JSON.new()
	var error := parser.parse(FileAccess.get_file_as_string(SETTINGS_FILE))
	if error != OK or not _valid_settings(parser.data):
		startup_error = "Saved MCP settings could not be read. Apply settings to replace them."
		push_warning(startup_error)
		return
	port = int(parser.data.port)
	if parser.data.enabled:
		startup_error = _configure(true, port, false)
		if not startup_error.is_empty():
			push_warning(startup_error)


func _valid_settings(data: Variant) -> bool:
	if not data is Dictionary or not data.get("enabled") is bool:
		return false
	var number = data.get("port")
	if not (number is float or number is int):
		return false
	return number >= 1 and number <= 65535 and number == int(number)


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
	var panel := SettingsPanel.instantiate()
	container.add_child(panel)
	var links: Node = container.get_node_or_null("Links")
	if links:
		container.move_child(panel, links.get_index())
	var toggle: CheckButton = panel.get_node("Enabled")
	var field: LineEdit = panel.get_node("PortRow/Port")
	field.text = str(port)
	toggle.set_pressed_no_signal(listener.is_listening())
	toggle.toggled.connect(func(on: bool): _apply_panel(panel, on, on))
	panel.get_node("PortRow/Apply").pressed.connect(func(): _apply_panel(panel, toggle.button_pressed, true))
	field.text_submitted.connect(func(_text: String): _apply_panel(panel, toggle.button_pressed, true))
	panel.visibility_changed.connect(func():
		if panel.is_visible_in_tree():
			field.text = str(port)
			toggle.set_pressed_no_signal(listener.is_listening())
			_show_error(panel, startup_error)
	)
	_show_error(panel, startup_error)


func _apply_panel(panel: Node, enabled: bool, read_port: bool) -> void:
	var toggle: CheckButton = panel.get_node("Enabled")
	var field: LineEdit = panel.get_node("PortRow/Port")
	var new_port := port
	var message := ""
	if read_port:
		var value := field.text.strip_edges()
		if not value.is_valid_int() or value.to_int() < 1 or value.to_int() > 65535:
			message = "Enter a port from 1 to 65535."
		else:
			new_port = value.to_int()
	if message.is_empty():
		message = _configure(enabled, new_port)
	if message.is_empty():
		field.text = str(port)
	elif listener.is_listening():
		message += " Listening on port %d." % port
	toggle.set_pressed_no_signal(listener.is_listening())
	_show_error(panel, message)


func _show_error(panel: Node, message: String) -> void:
	var label: Label = panel.get_node("Error")
	label.text = message
	label.visible = not message.is_empty()


func _process(_delta: float) -> void:
	if clients.size() < MAX_CLIENTS and listener.is_connection_available():
		var peer := listener.take_connection()
		if peer != null:
			clients.append(Client.new(peer))
	var now := Time.get_ticks_msec()
	pager.maintain(get_tree(), now)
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
				"mod_version": mod_version,
				"supports_graph_filters": true,
				"supports_graph_ports": true,
				"supports_graph_pages": true,
				"game_version": ProjectSettings.get_setting("application/config/version", ""),
			}}
		"get_graph_page":
			return pager.page(windows, request)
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
	listener.stop()
	pager.clear()
	for client in clients:
		client.peer.disconnect_from_host()
	clients.clear()
