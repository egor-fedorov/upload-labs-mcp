extends RefCounted
## One MCP dispatcher for the embedded endpoint and the standalone stdio host.

const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const JsonSize := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_size.gd")
const Schema := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/schema.gd")
const Jobs := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/jobs.gd")
const CATALOG := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/catalog.json"
const MODERN := "2026-07-28"
const VERSIONS := [MODERN, "2025-11-25", "2025-06-18"]
const CAPS := {"tools": {}, "resources": {}, "prompts": {}, "extensions": {"io.modelcontextprotocol/skills": {}}}
const VERSION := "0.3.0"
const INFO := {"name": "Upload Labs", "version": VERSION}
signal cancellation(owner: String, request_id: Variant)
const LEGACY := ["get_status", "get_graph", "get_node", "get_graph_page", "list_groups"]
const SKILL_FOR_PROMPT := {"compare_rebuild": "upload-labs-compare-rebuild",
	"investigate_idle": "upload-labs-investigate-idle", "inspect_resources": "upload-labs-trace-resources"}
var catalog: Dictionary
var tools := {}
var graph_pages := {}
var service: RefCounted
var live: Callable
var jobs := Jobs.new()

func configure(analytics: RefCounted, reader: Callable) -> void:
	service = analytics
	live = reader
	catalog = Wire.parse_bytes(FileAccess.get_file_as_bytes(CATALOG)).result
	for tool in catalog.tools:
		tools[tool.name] = tool

static func failure(id: Variant, code: int, message: String, data: Dictionary = {}) -> Dictionary:
	var error := {"code": code, "message": message}
	if not data.is_empty():
		error.data = data
	return {"jsonrpc": "2.0", "id": id, "error": error}

static func domain(code: String, hint: String, stage: String = "bridge") -> Dictionary:
	return {"error": {"code": code, "stage": stage, "hint": hint.left(700),
		"retryable": code in ["timeout", "scene_loading", "not_listening", "capture_busy"]}}

static func complete(id: Variant, payload: Dictionary, modern: bool, public_data := false) -> Dictionary:
	if modern:
		payload.merge({"resultType": "complete", "ttlMs": 0, "cacheScope": "public" if public_data else "private"})
	return {"jsonrpc": "2.0", "id": id, "result": payload}

func handle(msg: Variant, owner: String, progress := Callable(), delivery: Variant = null) -> Dictionary:
	if not msg is Dictionary or msg.get("jsonrpc") != "2.0" or not msg.get("method") is String:
		return failure(null, -32600, "Expected one JSON-RPC request.")
	var id = msg.get("id")
	if msg.has("id") and not (id is int or id is String):
		return failure(null, -32600, "Invalid request ID.")
	var p = msg.get("params", {})
	if not p is Dictionary or not p.get("_meta", {}) is Dictionary:
		return failure(id, -32602, "Expected a params object.")
	var meta: Dictionary = p.get("_meta", {})
	var revision = meta.get("io.modelcontextprotocol/protocolVersion")
	if revision != null and revision not in VERSIONS:
		return failure(id, -32022, "Unsupported protocol version.", {"requested": str(revision), "supported": VERSIONS})
	var modern: bool = revision == MODERN
	if modern and (not meta.get("io.modelcontextprotocol/clientInfo", {}) is Dictionary or not meta.get("io.modelcontextprotocol/clientCapabilities") is Dictionary):
		return failure(id, -32602, "Missing MCP client metadata.")
	var method: String = msg.method
	if not msg.has("id"):
		if method == "notifications/cancelled" and (p.get("requestId") is String or p.get("requestId") is int):
			cancellation.emit(owner, p.requestId)
			service.cancel_request(owner, p.requestId)
		return {}
	match method:
		"server/discover":
			return complete(id, {"supportedVersions": VERSIONS, "capabilities": CAPS,
				"_meta": {"io.modelcontextprotocol/serverInfo": INFO}}, modern, true)
		"initialize":
			if not p.get("protocolVersion") is String or not p.get("clientInfo") is Dictionary or not p.get("capabilities") is Dictionary:
				return failure(id, -32602, "Invalid initialization parameters.")
			return complete(id, {"protocolVersion": p.protocolVersion if p.protocolVersion in VERSIONS.slice(1) else "2025-11-25",
				"capabilities": CAPS, "serverInfo": INFO}, false)
		"ping":
			return complete(id, {}, modern)
		"tools/list", "prompts/list", "resources/list", "resources/templates/list", "skills/list":
			if p.get("cursor") != null:
				return failure(id, -32602, "Unknown catalog cursor.")
			var key := method.get_slice("/", 0) if method != "resources/templates/list" else "resourceTemplates"
			return complete(id, {key: catalog[key]}, modern, true)
		"skills/get":
			for entry in catalog.skills:
				if entry.uri == p.get("uri"):
					return complete(id, {"skill": entry}, modern, true)
			return failure(id, -32602, "Unknown packaged skill.")
		"prompts/get":
			var name_ = p.get("name")
			if not name_ is String or not SKILL_FOR_PROMPT.has(name_):
				return failure(id, -32602, "Unknown prompt.")
			var argument := "node_id" if name_ == "investigate_idle" else "category"
			var args = p.get("arguments", {})
			if not args is Dictionary or args.size() != 1 or not args.get(argument) is String:
				return failure(id, -32602, "Expected a selection for " + argument + ".")
			var selection := "{" + JSON.stringify(argument) + ": " + JSON.stringify(args[argument]) + "}"
			var body: String = catalog.instructions[SKILL_FOR_PROMPT[name_]] + "\n\nPlayer selection: " + selection
			return complete(id, {"messages": [{"role": "user", "content": {"type": "text", "text": body}}]}, modern)
		"resources/read":
			return await _read_resource(id, p.get("uri"), modern)
		"tools/call":
			var name_ = p.get("name")
			var args = p.get("arguments", {})
			if not name_ is String or not tools.has(name_):
				return failure(id, -32602, "Unknown tool.")
			if args is Dictionary:
				args = _integer_arguments(args, tools[name_].inputSchema)
			if not args is Dictionary or not Schema.accepts(args, tools[name_].inputSchema):
				return complete(id, _tool_result(domain("bad_request", "Arguments do not match the tool schema.", "input")), modern)
			var hint := _selector_error(name_, args)
			if not hint.is_empty():
				return complete(id, _tool_result(domain("bad_request", hint, "input")), modern)
			var token = meta.get("progressToken")
			var report: bool = progress.is_valid() and (token is int or token is String) and name_ == "snapshot" and args.get("action", "capture") == "capture"
			if report:
				progress.call(token, 0, "Waiting for a simulation tick")
			var value: Dictionary
			if name_ in LEGACY:
				value = await _legacy(name_, args, owner)
			else:
				value = await service.call_tool(name_, args, owner, id, tools[name_].outputSchema, delivery)
			if report and not value.has("error"):
				progress.call(token, 1, "Snapshot captured")
			var formatter := _validated.bind(value, tools[name_].outputSchema) if name_ in LEGACY else _tool_result.bind(value)
			var result = await jobs.run(formatter)
			if result == null:
				result = _tool_result(domain("capture_busy", "The output worker is busy. Retry the request.", "output"))
			return complete(id, result, modern)
	return failure(id, -32601, "Method not found.")

static func _selector_error(tool: String, args: Dictionary) -> String:
	if tool in ["get_graph", "get_graph_page"]:
		if args.get("category") != null or args.get("scope") != null:
			return 'Use categories=["hacking"] or group_ids on a live graph read.'
	if tool in ["snapshot", "query_graph", "diagnose", "observe"]:
		if args.get("categories") != null or args.get("group_ids") != null or (tool != "query_graph" and args.get("category") != null):
			return 'Put filters in scope, for example scope={"categories":["hacking"]}.'
	if tool == "query_graph":
		var mode = args.get("mode", "summary")
		if args.get("category") != null and mode != "search":
			return 'Use scope={"categories":["hacking"]} for a subsystem. category filters mode=search only.'
		for key in ["text", "node_type", "node_id", "target_id", "node_ids", "resource"]:
			if args.get(key) != null and mode not in SELECTOR_MODES[key]:
				return "%s requires mode %s." % [key, " or ".join(SELECTOR_MODES[key])]
	return ""


const SELECTOR_MODES := {
	"text": ["search"], "node_type": ["search"], "node_id": ["trace", "path"],
	"target_id": ["path"], "node_ids": ["nodes"], "resource": ["resources", "search", "trace", "path"],
}


static func _integer_arguments(args: Dictionary, schema: Dictionary) -> Dictionary:
	var result := args.duplicate()
	for key in args:
		if schema.properties.get(key, {}).get("type") == "integer":
			result[key] = Wire.integral(args[key])
	if args.get("scope") is Dictionary and args.scope.has("radius"):
		result.scope = args.scope.duplicate()
		result.scope.radius = Wire.integral(args.scope.radius)
	return result


func _read_resource(id: Variant, uri: Variant, modern: bool) -> Dictionary:
	if not uri is String:
		return failure(id, -32602, "Expected a resource URI.")
	var text_: String
	var mime: String
	if catalog.text.has(uri):
		text_ = catalog.text[uri]
		mime = "text/markdown" if uri.begins_with("skill://") else "text/plain"
	elif uri.begins_with("upload-labs://catalog/"):
		var resource_id: String = uri.trim_prefix("upload-labs://catalog/").uri_decode()
		if resource_id.is_empty() or resource_id.contains("/") or resource_id.length() > 256:
			return failure(id, -32602, "Invalid resource identifier.")
		var raw: Dictionary = await live.call("get_resource_info", {"resource_id": resource_id})
		if raw.has("error"):
			var code := -32603
			if raw.error.get("code") == "resource_not_found":
				code = -32602 if modern else -32002
			return failure(id, code, str(raw.error.get("message", "Resource unavailable.")), raw.error)
		if not Schema.accepts(raw.get("result"), catalog.resourceSchema) or raw.result.id != resource_id:
			return failure(id, -32603, "The game returned an invalid resource definition.")
		text_ = JSON.stringify(raw.result, "", false, true)
		mime = "application/json"
	else:
		return failure(id, -32602 if modern else -32002, "Unknown resource.", {"code": "resource_not_found"})
	return complete(id, {"contents": [{"uri": uri, "mimeType": mime, "text": text_}]}, modern, catalog.text.has(uri))

func _legacy(name_: String, args: Dictionary, owner: String) -> Dictionary:
	var params := {}
	for key in args:
		if args[key] != null:
			params[key] = args[key]
	var method := name_
	if method == "get_graph":
		var detailed: bool = params.get("include_ports", false)
		params.erase("include_ports")
		if detailed or params.get("include_neighbors", false) or params.has("categories") or params.has("group_ids"):
			method = "get_detailed_graph" if detailed else "get_filtered_graph"
	if method == "get_graph_page" and params.has("cursor"):
		var cursor: String = params.cursor
		if cursor.is_empty() or params.size() != 1:
			return domain("bad_request", "Continue with the nonempty cursor alone.", "input")
		var page = graph_pages.get(cursor.get_slice(".", 0))
		if page == null or page.owner != owner or page.expires < Time.get_ticks_msec():
			return domain("cursor_expired", "Start a new traversal in this client workspace.", "history")
	var raw: Dictionary = await live.call(method, params)
	if raw.has("error"):
		var err: Dictionary = raw.error
		if name_ == "get_status" and err.code in ["not_listening", "disabled", "game_not_found", "settings_missing"]:
			raw = {"result": {"status": "offline", "game_version": null, "reason": err.code}}
		else:
			return domain(err.code, err.get("message", str(err.code)), err.get("stage", "bridge"))
	if not raw.get("result") is Dictionary:
		return domain("invalid_result", "The game returned an invalid object.", "output")
	var data: Dictionary = raw.result
	if name_ == "get_status":
		data = data.duplicate()
		data.server_version = VERSION
		data.merge({"mod_version": null, "supports_snapshots": null if data.get("status") == "offline" else false,
			"supports_graph_filters": null if data.get("status") == "offline" else false,
			"supports_graph_pages": null if data.get("status") == "offline" else false,
			"supports_graph_ports": null if data.get("status") == "offline" else false})
	if method == "get_graph_page" and data.get("next_cursor") is String:
		var now := Time.get_ticks_msec()
		for prefix in graph_pages.keys():
			if graph_pages[prefix].expires < now:
				graph_pages.erase(prefix)
		var cursor: String = data.next_cursor
		if graph_pages.size() >= 64 and not graph_pages.has(cursor.get_slice(".", 0)):
			return domain("capacity_exceeded", "Wait for a live graph traversal to expire.", "history")
		graph_pages[cursor.get_slice(".", 0)] = {"owner": owner, "expires": now + 120000}
	return data

static func _validated(value: Dictionary, schema: Dictionary) -> Dictionary:
	if not JsonSize.fits(value, 8 * 1024 * 1024):
		return _tool_result(domain("response_too_large", "Narrow the scope or use get_graph_page.", "output"))
	if not Schema.accepts(value, schema):
		return _tool_result(domain("invalid_result", "The result did not match the tool contract.", "output"))
	return _tool_result(value)

static func _tool_result(value: Dictionary) -> Dictionary:
	return {"isError": value.has("error"), "structuredContent": value,
		"content": [{"type": "text", "text": JSON.stringify(value, "", false, true)}]}

func pump() -> void:
	service.pump()
	jobs.pump()

func close() -> void:
	service.close()
	jobs.close()
