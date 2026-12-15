extends RefCounted
## One bounded POST per TCP connection. The owner key is independent of the socket.

const RPC := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/rpc.gd")
const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const HEADER_LIMIT := 8192
const BODY_LIMIT := 65536
const LIMIT := HEADER_LIMIT + BODY_LIMIT
const REASONS := {200:"OK", 202:"Accepted", 400:"Bad Request", 403:"Forbidden", 404:"Not Found",
	405:"Method Not Allowed", 406:"Not Acceptable", 411:"Length Required", 413:"Content Too Large", 415:"Unsupported Media Type", 503:"Service Unavailable"}

var headers := {}
var owner := "http:local"
var body_at := 0
var length := 0
var id: Variant
var modern := false
var pending := false
var disconnected := false
var delivery := {"cancelled": false}


func finish(rpc: RefCounted, sent: bool) -> void:
	disconnected = true
	rpc.finish_http(delivery, sent)


func cancelled_response() -> PackedByteArray:
	return response(200, encode(RPC.complete(id, RPC._tool_result(RPC.domain("cancelled", "The operation was cancelled.", "request")), modern)))


static func response(code: int, body := PackedByteArray(), extra := "") -> PackedByteArray:
	var head := "HTTP/1.1 %d %s\r\nConnection: close\r\nContent-Length: %d\r\n" % [code, REASONS[code], body.size()]
	if not body.is_empty():
		head += "Content-Type: application/json\r\n"
	var data := (head + extra + "\r\n").to_ascii_buffer()
	data.append_array(body)
	return data

static func encode(msg: Dictionary) -> PackedByteArray:
	return JSON.stringify(msg, "", false, true).to_utf8_buffer()

func reject(code: int, rpc_code := -32600, hint := "Invalid HTTP request.", details := {}) -> Dictionary:
	return {"response": response(code, encode(RPC.failure(id, rpc_code, hint, details)), "Allow: POST\r\n" if code == 405 else "")}

func read(raw: PackedByteArray, port: int) -> Dictionary:
	if body_at == 0:
		# Scan only the small ASCII header prefix, even if a body arrived in the same read.
		var prefix := raw.slice(0, HEADER_LIMIT + 1).get_string_from_ascii()
		var boundary := prefix.find("\r\n\r\n")
		if boundary < 0:
			return reject(413) if raw.size() > HEADER_LIMIT else {}
		body_at = boundary + 4
		var lines := prefix.left(boundary).split("\r\n")
		var request := lines[0].split(" ")
		if request.size() != 3 or request[2] != "HTTP/1.1":
			return reject(400)
		for index in range(1, lines.size()):
			var colon := lines[index].find(":")
			var key := lines[index].left(colon).to_lower()
			if colon <= 0 or not key.replace("-", "_").is_valid_ascii_identifier():
				return reject(400)
			if headers.has(key) and key.begins_with("x-"):
				continue
			if headers.has(key) and key not in ["accept", "via", "cache-control"]:
				return reject(400)
			var value := lines[index].substr(colon + 1).strip_edges()
			headers[key] = str(headers[key]) + ", " + value if headers.has(key) else value
		var host: String = headers.get("host", "").to_lower()
		if host not in ["127.0.0.1:%d" % port, "localhost:%d" % port] or headers.get("origin", "http://" + host).to_lower() != "http://" + host:
			return reject(403)
		var path := request[1]
		if path.begins_with("/mcp?client="):
			var key := path.trim_prefix("/mcp?client=")
			if key.length() != 32 or not key.is_valid_hex_number(false) or key != key.to_lower():
				return reject(404)
			owner = "http:" + key
		elif path != "/mcp":
			return reject(404)
		if request[0] != "POST":
			return reject(405)
		if headers.get("content-type", "").get_slice(";", 0).strip_edges().to_lower() != "application/json":
			return reject(415)
		var accept_json := false
		for media in str(headers.get("accept", "")).to_lower().split(","):
			if media.get_slice(";", 0).strip_edges() in ["application/json", "application/*", "*/*"]:
				accept_json = true
		if not accept_json:
			return reject(406)
		if not headers.has("content-length"):
			return reject(411, -32600, "Send a fixed Content-Length of up to 65536 bytes. Chunked requests are unsupported.")
		var size_: String = headers["content-length"]
		if headers.has("transfer-encoding") or size_.is_empty() or not size_.is_valid_int() or size_[0] not in "0123456789" or size_.length() > 8:
			return reject(400)
		length = size_.to_int()
		if length > BODY_LIMIT:
			return reject(413)
	if raw.size() < body_at + length:
		return {}
	if raw.size() != body_at + length:
		return reject(400)
	return {"body": raw.slice(body_at)}


func _validated(parsed: Dictionary) -> Dictionary:
	if parsed.has("error"):
		return reject(400, -32700, "Invalid JSON.")
	var msg = parsed.result
	if not msg is Dictionary or not msg.get("method") is String or not msg.get("params", {}) is Dictionary:
		return reject(400)
	id = msg.get("id")
	if msg.has("id") and not (id is String or id is int):
		id = null
		return reject(400)
	var p: Dictionary = msg.get("params", {})
	var meta = p.get("_meta", {})
	if not meta is Dictionary:
		return reject(400)
	var revision: String = headers.get("mcp-protocol-version", "")
	var associated = meta.get("io.modelcontextprotocol/protocolVersion")
	modern = revision == RPC.MODERN or associated != null
	if modern:
		if revision.is_empty() or revision != associated or headers.get("mcp-method") != msg.method:
			return reject(400, -32020, "MCP request metadata does not match the HTTP headers.")
		if msg.method in ["resources/read", "tools/call", "prompts/get"]:
			var mirror = headers.get("mcp-name")
			if mirror is String and mirror.begins_with("=?base64?") and mirror.ends_with("?="):
				var data: String = mirror.substr(9, mirror.length() - 11)
				var decoded := Marshalls.base64_to_raw(data)
				mirror = decoded.get_string_from_utf8() if Marshalls.raw_to_base64(decoded) == data else null
			var key := "uri" if msg.method == "resources/read" else "name"
			if p.has(key) and mirror != p[key]:
				return reject(400, -32020, "Mcp-Name does not match the request.")
	if revision != "" and revision not in RPC.VERSIONS and msg.method != "initialize":
		return reject(400, -32022, "Unsupported protocol version.", {"requested": revision, "supported": RPC.VERSIONS})
	return {"message": msg}

func serve(rpc: RefCounted, bytes: PackedByteArray, client: RefCounted) -> void:
	pending = true
	var parsed = await rpc.jobs.run(Wire.parse_bytes.bind(bytes)) if bytes.size() > 2048 else Wire.parse_bytes(bytes)
	if disconnected:
		return
	if parsed == null:
		client.reply = response(503)
		pending = false
		return
	var validated := _validated(parsed)
	if validated.has("response"):
		client.reply = validated.response
		pending = false
		return
	if id != null and not rpc.begin_http(owner, id, delivery):
		client.reply = reject(400, -32600, "Request ID already in progress.").response
		pending = false
		return
	var payload: Dictionary = await rpc.handle(validated.message, owner, Callable(), delivery)
	if disconnected:
		rpc.discard_delivery(delivery)
		return
	if payload.is_empty():
		client.reply = response(202)
	else:
		var encoded = await rpc.jobs.run(encode.bind(payload))
		if disconnected:
			return
		var code := 200
		if modern and payload.has("error"):
			var reason = payload.error.code
			if reason == -32601:
				code = 404
			elif reason in [-32700, -32600, -32602, -32020, -32021, -32022]:
				code = 400
		if encoded == null:
			rpc.discard_delivery(delivery)
			client.reply = response(503)
		else:
			client.reply = response(code, encoded)
	pending = false
	client.last_activity = Time.get_ticks_msec()
