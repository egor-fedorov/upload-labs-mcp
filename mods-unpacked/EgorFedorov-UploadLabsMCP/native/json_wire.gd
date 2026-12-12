extends RefCounted
## Strict JSON for files and network boundaries. Godot's JSON parser converts every
## numeric token to a double, which loses snapshot ticks and some measurement values.

const MAX_BYTES := 8 * 1024 * 1024
const MAX_DEPTH := 64
const TOKEN := r'\G[ \t\r\n]*("(?:[^"\\\x00-\x1f]++|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|[{}\[\],:]|true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)'
var scanner := RegEx.new()
var source := ""
var at := 0
var token := ""
var invalid := false

# Apply only to fields declared as integers. Keep measurements and request IDs intact.
static func integral(value: Variant) -> Variant:
	if value is float and is_finite(value) and absf(value) <= 9007199254740991.0 and value == floorf(value):
		return int(value)
	return value


static func parse_bytes(bytes: PackedByteArray) -> Dictionary:
	if bytes.size() > MAX_BYTES:
		return {"error": {"code": "invalid_json", "message": "JSON exceeds the byte limit."}}
	var parser = new()
	parser.source = bytes.get_string_from_utf8()
	if parser.source.to_utf8_buffer() != bytes or parser.scanner.compile(TOKEN) != OK:
		return {"error": {"code": "invalid_json", "message": "Expected a UTF-8 JSON document."}}
	parser.advance()
	var value = parser.read_value(0)
	if parser.invalid or parser.token != "" or parser.at != parser.source.length():
		return {"error": {"code": "invalid_json", "message": "Invalid JSON at character %d." % parser.at}}
	return {"result": value}

func advance() -> void:
	var found := scanner.search(source, at)
	if found != null:
		at = found.get_end()
		token = found.get_string(1)
		return
	token = ""
	while at < source.length() and source.unicode_at(at) in [9, 10, 13, 32]:
		at += 1
	invalid = invalid or at != source.length()

func read_string() -> String:
	# Validate surrogate pairs explicitly. The engine is permissive for lone surrogates.
	var raw := token
	if not raw.contains("\\"):
		return raw.substr(1, raw.length() - 2)
	var escape := raw.find("\\")
	while escape != -1:
		if raw[escape + 1] == "u":
			var scalar := raw.substr(escape + 2, 4).hex_to_int()
			if scalar >= 0xd800 and scalar <= 0xdfff:
				var next := escape + 6
				if scalar > 0xdbff or raw.substr(next, 2) != "\\u":
					invalid = true
					return ""
				var low := raw.substr(next + 2, 4).hex_to_int()
				if low < 0xdc00 or low > 0xdfff:
					invalid = true
					return ""
				escape = next
		escape = raw.find("\\", escape + 2)
	var json := JSON.new()
	if json.parse(raw) != OK or not json.data is String:
		invalid = true
		return ""
	return json.data

func read_value(depth: int) -> Variant:
	if invalid or token.is_empty() or depth > MAX_DEPTH:
		invalid = true
		return null
	var current := token
	var value: Variant
	if current in ["{", "["]:
		var keyed := current == "{"
		value = {} if keyed else []
		var end := "}" if keyed else "]"
		advance()
		if token != end:
			while not invalid:
				if keyed:
					if not token.begins_with('"'):
						invalid = true
						break
					var key := read_string()
					advance()
					if token != ":" or value.has(key):
						invalid = true
						break
					advance()
					value[key] = read_value(depth + 1)
				else:
					value.append(read_value(depth + 1))
				if token == end:
					break
				if token != ",":
					invalid = true
					break
				advance()
	elif current.begins_with('"'):
		value = read_string()
	elif current == "true" or current == "false":
		value = current == "true"
	elif current == "null":
		value = null
	elif current.is_valid_int():
		value = current.to_int()
		if str(value) != current and current != "-0":
			invalid = true
	elif current.is_valid_float():
		value = current.to_float()
		if not is_finite(value):
			invalid = true
	else:
		invalid = true
	advance()
	return value
