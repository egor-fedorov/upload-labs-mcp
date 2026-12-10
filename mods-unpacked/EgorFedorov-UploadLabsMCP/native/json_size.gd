extends RefCounted
## Preflight the JSON size without allocating the serialization.

static func fits(value: Variant, limit: int) -> bool:
	var estimate = new()
	estimate.remaining = limit
	if estimate.measure(value, false):
		return true
	estimate.remaining = limit
	return estimate.measure(value, true)

var remaining: int
var string_sizes := {}

# Preflight the detached value on the worker. Repeated endpoint strings count at
# every occurrence, even when the game represents them with one shared allocation.
func measure(value: Variant, exact: bool) -> bool:
	match typeof(value):
		TYPE_ARRAY, TYPE_DICTIONARY:
			var keyed := value is Dictionary
			remaining -= 2 + maxi(0, value.size() - 1) + (value.size() if keyed else 0)
			if remaining < 0:
				return false
			for item in value:
				if keyed:
					if not measure(item, exact) or not measure(value[item], exact):
						return false
				elif not measure(item, exact):
					return false
		TYPE_STRING, TYPE_STRING_NAME:
			var word := str(value)
			if remaining < 2 + word.length():
				return false
			if not exact:
				# A Unicode scalar takes at most six bytes including JSON escaping.
				remaining -= 2 + 6 * word.length()
			elif string_sizes.has(word):
				remaining -= int(string_sizes[word])
			else:
				var size := 2
				for offset in range(0, word.length(), 8192):
					var part := word.substr(offset, 8192)
					size += JSON.stringify(part).to_utf8_buffer().size() - 2
					if size > remaining:
						return false
				if string_sizes.size() < 2048:
					string_sizes[word] = size
				remaining -= size
		TYPE_INT, TYPE_FLOAT:
			remaining -= JSON.stringify(value, "", false, true).length() if exact else 330
		TYPE_BOOL:
			remaining -= 4 if value else 5
		TYPE_NIL:
			remaining -= 4
		_:
			return false
	return remaining >= 0
