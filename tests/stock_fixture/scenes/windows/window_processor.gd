extends Control
var window := "processor"
var containers := []
var paused := false
var component: Node

func get_speed(level: int) -> float:
	return 256.0 * pow(2.0, level)
