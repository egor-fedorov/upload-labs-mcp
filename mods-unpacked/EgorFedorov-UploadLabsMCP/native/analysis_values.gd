extends RefCounted
## Pure operations shared by graph queries, differences, and diagnostic evidence.

const Model := preload("history_model.gd")
const Index := preload("graph_index.gd")
const MAX_SAFE_INT := 9007199254740991
const INT_MAX := 9223372036854775807
const INT_MIN := -INT_MAX - 1


static func failure(code: String, hint: String) -> Dictionary:
	return {"error": {"code": code, "hint": hint, "stage": "analysis", "retryable": false}}


static func fields(row: Dictionary, keys: Array) -> Dictionary:
	var kept := {}
	for key in keys:
		if row.has(key):
			kept[key] = row[key]
	return kept


static func context(snapshot: Dictionary) -> Dictionary:
	return fields(snapshot, ["snapshot_id", "session_id", "desktop_id", "tick", "captured_at", "phase"])


static func compatible(before: Dictionary, after: Dictionary) -> Dictionary:
	for key in ["session_id", "desktop_id"]:
		if not before.get(key) or not same(before[key], after.get(key)):
			return failure("stale_session", "Snapshots have different or missing %s." % key)
	for key in ["schema_version", "phase", "game_version"]:
		if not same(before.get(key), after.get(key)):
			return failure("incompatible_snapshot", "Snapshot %s must match." % key)
	var left := Model.scope_of(before.get("scope"))
	var right := Model.scope_of(after.get("scope"))
	if left.has("error") or right.has("error") or not same(left.result, right.result):
		return failure("incompatible_snapshot", "Use the same selection and capture options.")
	for key in ["tick", "monotonic_ms"]:
		if before.has(key) and after.has(key) and before[key] > after[key]:
			return failure("incompatible_snapshot", "The baseline must be the earlier snapshot.")
	return {}


static func field(row: Dictionary, key: String) -> Dictionary:
	if not row.has(key):
		return {"state": "absent"}
	if row[key] == null:
		return {"state": "unavailable"}
	return {"state": "observed", "value": row[key]}


static func metric(port: Dictionary, name: String) -> Dictionary:
	var observation := field(port, name)
	for key in port.get("metrics", {}).get(name, {}):
		if key != "value":
			observation[key] = port.metrics[name][key]
	return observation


static func number(observation: Dictionary) -> Variant:
	if observation.state == "exact_integer" and observation.get("exact") is String:
		# Snapshot validation checks the canonical signed 64-bit decimal at ingestion.
		return observation.exact.to_int()
	if observation.state == "observed":
		var value = observation.get("value")
		if value is int:
			if value < -MAX_SAFE_INT or value > MAX_SAFE_INT:
				return failure("invalid_measurement", "Use an exact_integer string for large integer measurements.")
			return value
		if value is float and is_finite(value):
			return value
	return null


static func finite_number(value: Variant) -> bool:
	return value is int or (value is float and is_finite(value))


static func _int_float_order(integer: int, real: float) -> int:
	# A double can round an adjacent 64-bit integer to the same value.
	if real >= 9223372036854775808.0:
		return -1
	if real < -9223372036854775808.0:
		return 1
	var truncated := int(real)
	if integer != truncated:
		return -1 if integer < truncated else 1
	if real == float(truncated):
		return 0
	return 1 if real < 0 else -1


static func order(a: Variant, b: Variant) -> int:
	if a is int and b is float:
		return _int_float_order(a, b)
	if a is float and b is int:
		return -_int_float_order(b, a)
	if a == b:
		return 0
	return -1 if a < b else 1


static func same(a: Variant, b: Variant) -> bool:
	if a is Dictionary and b is Dictionary:
		if a.size() != b.size():
			return false
		for key in a:
			if not b.has(key) or not same(a[key], b[key]):
				return false
		return true
	if a is Array and b is Array:
		if a.size() != b.size():
			return false
		for i in a.size():
			if not same(a[i], b[i]):
				return false
		return true
	if (finite_number(a) or a is bool) and (finite_number(b) or b is bool):
		return order(int(a) if a is bool else a, int(b) if b is bool else b) == 0
	if typeof(a) != typeof(b):
		return false
	return a == b


static func _sum_digits(a: int, b: int) -> String:
	# Opposite-signed readings can differ by up to 2^64-1. Avoid signed overflow
	# even for abs(INT_MIN), which cannot itself be stored in a Godot int.
	var left := str(a).trim_prefix("-")
	var right := str(b).trim_prefix("-")
	var carry := 0
	var digits := ""
	for offset in range(1, maxi(left.length(), right.length()) + 1):
		var total := carry
		if offset <= left.length():
			total += left.unicode_at(left.length() - offset) - 48
		if offset <= right.length():
			total += right.unicode_at(right.length() - offset) - 48
		digits = String.chr(48 + total % 10) + digits
		carry = int(total >= 10)
	return "1" + digits if carry else digits


static func delta(old_value: Variant, new_value: Variant) -> Variant:
	if (old_value is int) != (new_value is int):
		var real: float = new_value if new_value is float else old_value
		var integer: int = new_value if new_value is int else old_value
		if real >= -9223372036854775808.0 and real < 9223372036854775808.0 and real == floorf(real):
			new_value = int(new_value)
			old_value = int(old_value)
		elif integer < -MAX_SAFE_INT or integer > MAX_SAFE_INT:
			return {"state": "precision_lost"}
	if new_value is float or old_value is float:
		var change := float(new_value) - float(old_value)
		return change if is_finite(change) else {"state": "non_finite"}
	if old_value < 0 and new_value > INT_MAX + old_value:
		return {"state": "exact_integer", "exact": _sum_digits(old_value, new_value)}
	if old_value > 0 and new_value < INT_MIN + old_value:
		return {"state": "exact_integer", "exact": "-" + _sum_digits(old_value, new_value)}
	var change: int = new_value - old_value
	if change < -MAX_SAFE_INT or change > MAX_SAFE_INT:
		return {"state": "exact_integer", "exact": str(change)}
	return change


static func union_keys(left: Dictionary, right: Dictionary) -> Array:
	return Index.sorted_keys(left.merged(right))
