extends Node
## Disposable test mod, built only by real_game_smoke.py for its temporary profile.

var token := 0
var first := 0
var last := 0
var attached := false
var previous_source: Node
var previous_target: Node
var witness: Node
var witness_label: Label
var intermediate := ""
var intermediate_reads := 0

func _process(_delta: float) -> void:
	if not FileAccess.file_exists("user://rc-harness.marker"):
		return
	var desktop = Globals.desktop
	if not is_instance_valid(desktop) or not is_instance_valid(desktop.windows):
		return
	if not attached and desktop.windows.get_child_count() > 0 and not FileAccess.file_exists("user://rc-demo.marker"):
		for node in desktop.windows.get_children():
			var title = node.get_node_or_null("TitlePanel/TitleContainer/Title")
			if title is Label and node.get("window") != "group":
				witness = node
				witness_label = title
				break
		Signals.tick.connect(_early)
		Signals.tick.connect(_sample_intermediate)
		Signals.tick.connect(_late)
		attached = true
	if not FileAccess.file_exists("user://rc-action.json"):
		return
	var req = JSON.parse_string(FileAccess.get_file_as_string("user://rc-action.json"))
	DirAccess.remove_absolute(ProjectSettings.globalize_path("user://rc-action.json"))
	var reply := {"ok": false, "early": first, "late": last}
	var w = instance_from_id(int(req.get("node_id", "0"))) if req.has("node_id") else null
	if is_instance_valid(w) and w.get_parent() == desktop.windows:
		match req.action:
			"pause":
				w.propagate_call("set_paused", [req.value])
				reply.ok = w.paused == req.value
			"upgrade":
				var c = w.get("component")
				if is_instance_valid(c) and c.can_upgrade():
					reply["price"] = c.cost
					reply["before_level"] = c.level
					reply["before_speed"] = w.get_speed(c.level)
					reply["displayed_price"] = w.upgrade_button.get_node("UpgradeContainer/CostContainer/Label").text
					reply["ui_price_matches"] = reply.displayed_price == Utils.print_string(c.cost, true)
					w._on_upgrade_button_pressed()
					reply["after_level"] = c.level
					reply["after_speed"] = w.get_speed(c.level)
					reply.ok = c.level == reply.before_level + 1
			"disconnect":
				for p in w.containers:
					if str(p.id) == str(req.port_id) and not p.outputs.is_empty():
						previous_source = p
						previous_target = p.outputs[0]
						if req.has("target_id"):
							for target in p.outputs:
								if str(target.id) == str(req.target_id):
									previous_target = target
									break
							if str(previous_target.id) != str(req.target_id):
								break
						Signals.delete_connection.emit(previous_source.id, previous_target.id)
						reply.ok = not p.outputs.has(previous_target)
						break
			"shortfall":
				# Use a stock Process and its own predicate as an independent oracle.
				# Freeze only this fixture's chosen stock by detaching its supplier.
				for process in w.find_children("*", "", true, false):
					if process.get_script() == null or process.get_script().resource_path.trim_suffix("c") != "res://scripts/process.gd":
						continue
					for input in process.resources:
						if input.required > 0 and str(input.id) == str(req.port_id):
							if is_instance_valid(input.input):
								Signals.delete_connection.emit(input.input.id, input.id)
							input.count = 0.0
							reply["needed"] = input.required
							reply["gate_open"] = process.should_process()
							reply.ok = not reply.gate_open
							reply["stock"] = input.count
							reply["node_id"] = str(w.get_instance_id())
							reply["port_id"] = str(input.id)
	elif req.action == "prepare_client":
		var panel := get_tree().root.find_child("MCPServerSettings", true, false)
		if panel != null:
			var prepare: Button = panel.get_node("ClientRow/Prepare")
			if not prepare.disabled:
				prepare.pressed.emit()
				while panel.installing != null:
					await get_tree().process_frame
			reply.ok = not panel.get_node("ClientRow/Config").disabled
			reply.feedback = panel.get_node("Feedback").text
			if reply.ok:
				reply.config = panel.client.configuration()
	elif req.action == "quit":
		reply.ok = true
		get_tree().quit.call_deferred()
	elif req.action == "settings_path":
		var path := ProjectSettings.globalize_path("user://upload-labs-mcp.json").replace("\\", "/")
		var compat := OS.get_environment("STEAM_COMPAT_DATA_PATH").replace("\\", "/")
		var panel_path := "res://mods-unpacked/EgorFedorov-UploadLabsMCP/ui/settings_panel.gd"
		if not ResourceLoader.exists(panel_path):
			panel_path = "res://mods-unpacked/EgorFedorov-UploadLabsMCP/settings_panel.gd" # 0.1.0 ZIP
		var panel_script = load(panel_path)
		reply["game_path"] = path
		reply["companion_path"] = panel_script.settings_path(path, compat)
		reply.ok = true
	elif req.action == "frame_wire":
		var source = instance_from_id(int(req.source_id))
		var target = instance_from_id(int(req.target_id))
		var camera = get_viewport().get_camera_2d()
		if is_instance_valid(camera) and is_instance_valid(source) and is_instance_valid(target):
			# Arrange the two windows on unused desktop space before capturing the baseline.
			var right_edge: float = source.global_position.x
			for window in desktop.windows.get_children():
				if window is Control:
					right_edge = maxf(right_edge, window.global_position.x + window.size.x)
			source.global_position = Vector2(right_edge + 1600.0, source.global_position.y)
			target.global_position = source.global_position + Vector2(source.size.x + 235.0, 100.0)
			var bounds := Rect2(source.global_position, source.size).merge(Rect2(target.global_position, target.size))
			camera.global_position = bounds.get_center()
			var scale_factor = minf(1.0, minf(1030.0 / maxf(1.0, bounds.size.x), 450.0 / maxf(1.0, bounds.size.y)))
			camera.zoom = Vector2.ONE * scale_factor
			camera.global_position.y -= 95.0 / scale_factor
			camera.reset_smoothing()
			reply.ok = true
	elif req.action == "check_toast":
		reply["visible"] = false
		for label in get_tree().root.find_children("*", "", true, false):
			if (label is Label or label is RichTextLabel) and label.is_visible_in_tree():
				var message: String = label.tr(label.text).to_lower()
				if "tokens claimed" in message or "thank you!" in message:
					reply.visible = true
					break
		reply.ok = true
	elif req.action == "screenshot":
		await RenderingServer.frame_post_draw
		var frame := get_viewport().get_texture().get_image()
		reply.ok = frame != null and frame.save_png("user://rc-frame.png") == OK
	elif req.action == "prepare_processor":
		var stock: Node
		for node in desktop.windows.get_children():
			if str(node.get("window")) == "processor" or node.scene_file_path.get_file() == "window_processor.tscn":
				var c = node.get("component")
				if is_instance_valid(c):
					stock = node
					break
		if not is_instance_valid(stock):
			stock = load("res://scenes/windows/window_processor.tscn").instantiate()
			Signals.create_window.emit(stock)
			reply["created"] = true
		if is_instance_valid(stock) and stock.get_parent() == desktop.windows:
			var c = stock.component
			reply["original_level"] = c.level
			reply["max_level"] = c.max_level
			reply["script"] = stock.get_script().resource_path
			reply["component_script"] = c.get_script().resource_path
			if c.maxed or not is_finite(c.cost):
				# Seed a reproducible upgrade opportunity in this copied save.
				c.level = 1
				c.update_all()
				stock.update_all()
			reply["test_funds_added"] = Globals.currencies[c.currency] < c.cost
			if reply.test_funds_added:
				# This test mod is built only inside a verified disposable save directory.
				Globals.currencies[c.currency] = c.cost * 2.0
			reply["node_id"] = str(stock.get_instance_id())
			reply.ok = c.can_upgrade()
	elif req.action == "order":
		var timer = get_tree().root.find_child("SecTimer", true, false)
		reply["callbacks"] = []
		if is_instance_valid(timer):
			for link in timer.timeout.get_connections():
				reply.callbacks.append([str(link.callable.get_method()), link.flags])
		reply["negative_control"] = intermediate
		reply["intermediate_reads"] = intermediate_reads
		if is_instance_valid(witness):
			reply["node_id"] = str(witness.get_instance_id())
		reply.ok = first > 0 and first == last and intermediate_reads > 0 and reply.has("node_id")
	var out := FileAccess.open("user://rc-response.json.tmp", FileAccess.WRITE)
	out.store_string(JSON.stringify(reply, "", false, true))
	out.close()
	DirAccess.rename_absolute(ProjectSettings.globalize_path("user://rc-response.json.tmp"), ProjectSettings.globalize_path("user://rc-response.json"))

func _early() -> void:
	token += 1
	first = token
	if is_instance_valid(witness_label):
		witness_label.text = "MIXED-%d" % token

func _sample_intermediate() -> void:
	if is_instance_valid(witness_label) and witness_label.text == "MIXED-%d" % token and first != last:
		intermediate = witness_label.text
		intermediate_reads += 1

func _late() -> void:
	last = token
	if is_instance_valid(witness_label):
		witness_label.text = "POST-%d" % token
