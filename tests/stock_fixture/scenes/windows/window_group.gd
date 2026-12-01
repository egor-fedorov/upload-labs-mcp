extends Control
## Synthetic frame with geometry membership over selectable siblings.
var window := "group"
var custom_name := "Benchmark"
var containers: Array = []
var paused := false

func get_selection() -> Array:
	var result := [self]
	var bounds := get_rect().grow(20)
	for sibling in get_parent().get_children():
		if sibling != self and sibling is Control and sibling.is_in_group("selectable"):
			if bounds.encloses(sibling.get_rect()):
				result.append(sibling)
	return result
