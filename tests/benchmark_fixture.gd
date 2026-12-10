extends "res://fixture_base.gd"
## Switch topologies between calls to the packaged bridge. The simulation timer
## and settings control come from the same scene as the stdio integration tests.

var profiling := false
var active_us := []
var active_start := 0

func _initialize() -> void:
	super()
	instrument_bridge.call_deferred()

func instrument_bridge() -> void:
	# Time only ticks with a ready capture request. Bracket the *same* production
	# callback, leaving the game's simulation timer and tick listener order intact.
	bridge.clock.post_tick.disconnect(bridge._capture_waiting)
	bridge.clock.post_tick.connect(_start_active)
	bridge.clock.post_tick.connect(bridge._capture_waiting)
	bridge.clock.post_tick.connect(_end_active)

func _start_active() -> void:
	if profiling and bridge.encodings.size() < 2:
		for ticket in bridge.captures.pending:
			if ticket.frozen.is_empty() and not ticket.is_cancelled():
				active_start = Time.get_ticks_usec()
				break

func _end_active() -> void:
	if active_start > 0:
		active_us.append(Time.get_ticks_usec() - active_start)
		active_start = 0

func _process(delta: float) -> bool:
	if not FileAccess.file_exists("res://stage"):
		return false
	var command := FileAccess.get_file_as_string("res://stage")
	if not command.begins_with("bench "):
		return super(delta)
	var report := {}
	if command == "bench profile_start":
		active_us.clear()
		profiling = true
	elif command == "bench profile_end":
		profiling = false
		report.active_us = active_us
	else:
		var parts := command.split(" ")
		var shape := parts[1]
		var count := int(parts[2])
		if is_instance_valid(globals.desktop):
			globals.desktop.free()
		make_desktop()
		match shape:
			"ring", "overlap", "frames":
				make_ring(count)
			"chain", "hub":
				var origin: Port
				for i in range(count):
					var input := _add_port("Node%d" % i, "i", "input")
					if i > 0:
						origin.outputs.append(input)
						input.input = origin
					if shape == "chain" or i == 0:
						origin = _attach_port(input.get_parent(), "o", "output")
		report.local_id = str(windows.get_child(count - 1).get_instance_id())
		report.second_id = str(windows.get_child(count - 2).get_instance_id())
		report.group_ids = []
		if shape in ["overlap", "frames"]:
			for i in count:
				var child := windows.get_child(i) as Control
				child.add_to_group("selectable")
				child.position.x = i
				child.size = Vector2.ONE
				if shape == "frames" and i < 12:
					child.set("window", "payload")
			var frame_count := int(parts[3]) if shape == "frames" else 2
			for i in frame_count:
				var frame := preload("res://scenes/windows/window_group.gd").new()
				frame.name = "Frame%d" % i
				frame.window = "group"
				frame.custom_name = "Benchmark"
				frame.position.x = i if shape == "frames" else i * count * 0.3
				frame.size = Vector2(count * 0.7, 42)
				windows.add_child(frame)
				report.group_ids.append(str(frame.get_instance_id()))
			if shape == "frames":
				var expected := {}
				var nodes := {}
				for i in 12:
					var window := windows.get_child(i)
					nodes[str(window.get_instance_id())] = true
				for frame: Node in windows.get_children():
					if frame.is_in_group("selectable"):
						continue
					var members := []
					for member: Node in frame.get_selection():
						var id := str(member.get_instance_id())
						if nodes.has(id):
							members.append(id)
					if not members.is_empty():
						expected[str(frame.get_instance_id())] = members
				report.expected_groups = expected
	FileAccess.open("res://controls.json", FileAccess.WRITE).store_string(JSON.stringify(report))
	DirAccess.remove_absolute(ProjectSettings.globalize_path("res://stage"))
	return false
