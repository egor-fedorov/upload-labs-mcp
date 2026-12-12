extends VBoxContainer

signal settings_requested(enabled: bool, port: int)
signal refresh_requested
signal activity_requested

const Installer := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/client_installer.gd")

var client := Installer.new()
var installing: Thread
var endpoint := ""
var listening := false
var current_port: int


func configure(version: String, settings_file: String) -> void:
	$Enabled.toggled.connect(func(on: bool): _request_settings(on, on))
	$PortRow/Apply.pressed.connect(func(): _request_settings($Enabled.button_pressed, true))
	$PortRow/Port.text_submitted.connect(func(_value: String): _request_settings($Enabled.button_pressed, true))
	$ActivityTimer.timeout.connect(func(): activity_requested.emit())
	$Title.text = "MCP Server  v%s" % version
	var host_path := Installer.host_path(ProjectSettings.globalize_path(settings_file))
	var path_button: Button = $CopyRow/SettingsPath
	path_button.tooltip_text = host_path
	path_button.pressed.connect(func(): _copy(host_path, "Settings path copied."))
	var problem := client.configure(version, settings_file)
	$ClientRow/Prepare.disabled = not problem.is_empty()
	$ClientRow/Prepare.tooltip_text = problem
	$ClientRow/Prepare.pressed.connect(_prepare)
	$ClientRow/Config.pressed.connect(func(): _copy(JSON.stringify({"mcpServers": {"upload_labs": client.configuration()}}, "  "), "Local client configuration copied."))
	$CopyRow/Doctor.pressed.connect(func(): _copy(client.doctor_command(), "Doctor command copied."))
	$CopyRow/URL.pressed.connect(func(): _copy(endpoint + "?client=" + Crypto.new().generate_random_bytes(16).hex_encode(), "MCP URL copied for this client."))
	_client_buttons(problem.is_empty() and client.installed())
	visibility_changed.connect(_refresh_timer)
	_refresh_timer()
	set_process(false)


func show_settings(enabled: bool, port: int, message: String) -> void:
	_clear_manual()
	listening = enabled
	current_port = port
	$Enabled.set_pressed_no_signal(enabled)
	$PortRow/Port.text = str(port)
	$Status.text = "Listening on 127.0.0.1:%d" % port if enabled else "Bridge disabled"
	show_endpoint(port)
	if not message.is_empty() and enabled:
		message += " Listening on port %d." % port
	$Error.text = message
	$Error.visible = not message.is_empty()


func _request_settings(enabled: bool, read_port: bool) -> void:
	var port := current_port
	if read_port:
		var value: String = $PortRow/Port.text.strip_edges()
		if not value.is_valid_int() or value.to_int() < 1 or value.to_int() > 65535:
			show_settings(listening, current_port, "Enter a port from 1 to 65535.")
			return
		port = value.to_int()
	settings_requested.emit(enabled, port)


static func settings_path(game_path: String, compatdata: String) -> String:
	return Installer.settings_path(game_path, compatdata)


func show_endpoint(port: int) -> void:
	endpoint = "http://127.0.0.1:%d/mcp" % port
	$Endpoint.text = endpoint
	$CopyRow/URL.tooltip_text = "Copy a local URL with a separate workspace for this client."


func _client_buttons(ready: bool) -> void:
	$ClientRow/Config.disabled = not ready
	$CopyRow/Doctor.disabled = not ready
	$CopyRow/Doctor.tooltip_text = client.doctor_command() if ready else "Choose Prepare local client first."


func _prepare() -> void:
	if installing != null:
		return
	$ClientRow/Prepare.disabled = true
	_client_buttons(false)
	_feedback("Verifying and preparing the local client…")
	installing = Thread.new()
	if installing.start(client.prepare) != OK:
		installing = null
		$ClientRow/Prepare.disabled = false
		_feedback("Could not start preparation. Try again.")
		return
	set_process(true)


func _process(_delta: float) -> void:
	if installing == null or installing.is_alive():
		return
	var error: String = installing.wait_to_finish()
	installing = null
	set_process(false)
	$ClientRow/Prepare.disabled = false
	_client_buttons(error.is_empty())
	_feedback("Local client ready. Copy its configuration or doctor command." if error.is_empty() else error)


func _exit_tree() -> void:
	if installing != null:
		installing.wait_to_finish()


func show_activity(last_request_ms: int) -> void:
	if last_request_ms < 0:
		$Activity.text = "Last request: none"
	else:
		var seconds := floori((Time.get_ticks_msec() - last_request_ms) / 1000.0)
		$Activity.text = "Last request: %d s ago" % seconds


func _refresh_timer() -> void:
	if is_visible_in_tree():
		refresh_requested.emit()
		$ActivityTimer.start()
	else:
		$ActivityTimer.stop()
		$Feedback.hide()
		_clear_manual()


func _feedback(message: String) -> void:
	_clear_manual()
	$Feedback.text = message
	$Feedback.show()


func _copy(value: String, confirmation: String) -> void:
	if DisplayServer.has_feature(DisplayServer.FEATURE_CLIPBOARD):
		DisplayServer.clipboard_set(value)
		_feedback(confirmation)
	else:
		_show_manual(value)


func _clear_manual() -> void:
	$ManualCopy.hide()
	$ManualCopy.clear()


func _show_manual(value: String) -> void:
	_feedback("Clipboard unavailable. Scroll or select the text below. Keep paths and URLs private.")
	var field: TextEdit = $ManualCopy
	field.text = value
	field.show()
	field.grab_focus()
	field.select_all()
