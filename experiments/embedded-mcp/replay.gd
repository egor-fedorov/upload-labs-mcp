extends SceneTree
## Separate, test-only headless stdio process. Its input file is selected at launch.

const MODERN := "2026-07-28"
const LIMIT := 8 * 1024 * 1024

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		quit(2)
		return
	var pending := PackedByteArray()
	while true:
		# A pipe read blocks until the requested byte count or EOF, even after a newline.
		var next := OS.read_buffer_from_stdin(1)
		if next.is_empty():
			break
		if next[0] == 10:
			var request = JSON.parse_string(pending.get_string_from_utf8())
			pending.clear()
			if request is Dictionary and request.has("id"):
				answer(request, args[0])
		elif pending.size() < 16384:
			pending.append(next[0])
		else:
			quit(2)
			return
	quit()

func answer(message: Dictionary, path: String) -> void:
	var id = message.id if message.id is String else int(message.id)
	var result := {}
	var params: Dictionary = message.get("params", {})
	match message.get("method"):
		"server/discover":
			result = {"supportedVersions": [MODERN], "capabilities": {"tools": {}}}
		"tools/list":
			result = {"tools": [{"name": "archive_summary", "description": "Count nodes and wires in the test archive",
				"inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}}]}
		"tools/call":
			if params.get("name") != "archive_summary" or params.get("arguments", {}) != {}:
				print(JSON.stringify({"jsonrpc": "2.0", "id": id, "error": {"code": -32602, "message": "Unknown query"}}))
				return
			var file := FileAccess.open(path, FileAccess.READ)
			var doc = null
			if file != null and file.get_length() <= LIMIT:
				doc = JSON.parse_string(file.get_as_text())
			var valid: bool = doc is Dictionary and doc.get("schema_version") == 1 and doc.get("connections") is Array and doc.get("nodes") is Array and doc.get("external_node_ids") is Array
			var data := {"error": "Unsupported test archive"}
			if valid:
				data = {"selected": doc.nodes.size() - doc.external_node_ids.size(), "connections": doc.connections.size(),
					"phase": doc.phase, "tick": int(doc.tick), "session_id": doc.session_id}
			result = {"isError": not valid, "structuredContent": data, "content": [{"type": "text", "text": JSON.stringify(data)}]}
		_:
			print(JSON.stringify({"jsonrpc": "2.0", "id": id, "error": {"code": -32601, "message": "Method not found"}}))
			return
	result.merge({"resultType": "complete", "ttlMs": 0, "cacheScope": "private"})
	print(JSON.stringify({"jsonrpc": "2.0", "id": id, "result": result}))
