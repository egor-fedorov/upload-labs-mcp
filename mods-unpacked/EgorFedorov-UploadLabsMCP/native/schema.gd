extends RefCounted
## Implements the JSON Schema keywords actually used by the bundled contract.

const SNAPSHOT_FILE := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/snapshot.schema.json"

static func snapshot_schema() -> Dictionary:
	return JSON.parse_string(FileAccess.get_file_as_string(SNAPSHOT_FILE))

static func accepts(value: Variant, schema: Dictionary) -> bool:
	return _matches(value, schema, schema.get("$defs", {}), 0)

static func _matches(value: Variant, spec: Dictionary, defs: Dictionary, depth: int) -> bool:
	if depth > 80:
		return false
	if spec.has("$ref"):
		var name := str(spec["$ref"]).trim_prefix("#/$defs/")
		return defs.has(name) and _matches(value, defs[name], defs, depth + 1)
	for option in spec.get("allOf", []):
		if not _matches(value, option, defs, depth + 1):
			return false
	for union in ["anyOf", "oneOf"]:
		if spec.has(union):
			var count := 0
			for option in spec[union]:
				if _matches(value, option, defs, depth + 1):
					count += 1
					if union == "anyOf":
						break
			if count == 0 or (union == "oneOf" and count != 1):
				return false
	if spec.has("const") and not _equal(value, spec.const):
		return false
	if spec.has("enum"):
		var found := false
		for member in spec.enum:
			if _equal(value, member):
				found = true
				break
		if not found:
			return false
	match spec.get("type"):
		"object":
			if not value is Dictionary:
				return false
			var props: Dictionary = spec.get("properties", {})
			for key in spec.get("required", []):
				if not value.has(key):
					return false
			for key in value:
				var child = props.get(key, spec.get("additionalProperties", true))
				if child is bool:
					if not child:
						return false
				elif not _matches(value[key], child, defs, depth + 1):
					return false
			return true
		"array":
			if not value is Array or value.size() < spec.get("minItems", 0) or value.size() > spec.get("maxItems", 2147483647):
				return false
			if spec.has("items"):
				for item in value:
					if not _matches(item, spec.items, defs, depth + 1):
						return false
		"string":
			if not value is String or value.length() < spec.get("minLength", 0) or value.length() > spec.get("maxLength", 2147483647):
				return false
			if spec.has("pattern") and RegEx.create_from_string(spec.pattern).search(value) == null:
				return false
		"integer", "number":
			if not value is int and (spec.type == "integer" or not value is float):
				return false
			if value is float and not is_finite(value):
				return false
			if spec.has("minimum") and value < spec.minimum or spec.has("maximum") and value > spec.maximum:
				return false
			if spec.has("exclusiveMinimum") and value <= spec.exclusiveMinimum or spec.has("exclusiveMaximum") and value >= spec.exclusiveMaximum:
				return false
		"null":
			return value == null
		"boolean":
			return value is bool
	return true

static func _equal(a: Variant, b: Variant) -> bool:
	if typeof(a) != typeof(b):
		return (a is int or a is float) and (b is int or b is float) and a == b
	return a == b
