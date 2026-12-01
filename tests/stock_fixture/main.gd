extends Node
## A disposable stand-in for the stock timer entry point. Its two writers
## deliberately disagree until the last synchronous subscriber has returned.

var revision := 0

func _on_sec_timer_timeout() -> void:
	revision += 1
	var globals := get_node("/root/Globals")
	globals.stats.elapsed_time = revision * 0.05
	get_node("/root/Signals").emit_signal("tick")
