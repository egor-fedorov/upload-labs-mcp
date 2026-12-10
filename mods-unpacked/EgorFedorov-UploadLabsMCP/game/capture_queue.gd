extends RefCounted
## Owned by the main thread. Both transports wait on the same post-tick copies.

const Clock := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/capture_clock.gd")
const Model := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/game/capture_model.gd")
const TIMEOUT_MS := 2000

class Request:
	signal completed(response: Dictionary)
	var scope: Dictionary
	var desktop: String
	var budget: String
	var queued_at := Time.get_ticks_msec()
	var cancellation: RefCounted
	var frozen := {}

	func is_cancelled() -> bool:
		return cancellation != null and cancellation.is_cancelled()

var pending: Array[Request] = []
var last_frame := -1


func enqueue(ticket: Request, params: Dictionary, clock: Clock) -> Dictionary:
	var issue := clock.issue()
	if not issue.is_empty():
		return {"error": issue}
	var scope := Model.scope_of(params)
	if scope.has("error"):
		return scope
	ticket.scope = scope
	ticket.desktop = clock.desktop_id
	ticket.budget = params.get("budget", "normal")
	pending.append(ticket)
	return {}


func capture_waiting(clock: Clock, tree: SceneTree) -> void:
	var frame := Engine.get_process_frames()
	if frame == last_frame:
		return
	var first: Request
	for ticket in pending:
		if ticket.frozen.is_empty() and not ticket.is_cancelled():
			first = ticket
			break
	if first == null:
		return
	last_frame = frame
	var start := Time.get_ticks_usec()
	clock.sync(tree)
	var response: Dictionary
	if first.desktop != clock.desktop_id:
		response = Model.error("stale_session", "The desktop changed while waiting for a tick.")
	else:
		var issue := clock.post_tick_issue()
		if issue.is_empty():
			response = Model.new().capture(clock.indexed_windows, first.scope, first.budget,
				clock.stamp(), clock.frames(), start)
		else:
			response = {"error": issue}
	for ticket in pending:
		if ticket.frozen.is_empty() and ticket.desktop == first.desktop and ticket.budget == first.budget and ticket.scope == first.scope:
			ticket.frozen = response


func deliver(now: int, desktop: String) -> void:
	if pending.is_empty():
		return
	for ticket: Request in pending.duplicate():
		if ticket.is_cancelled():
			ticket.frozen = Model.error("cancelled", "Snapshot request cancelled.")
		elif ticket.frozen.is_empty():
			if ticket.desktop != desktop:
				ticket.frozen = Model.error("stale_session", "The desktop changed while waiting for a tick.")
			elif now - ticket.queued_at > TIMEOUT_MS:
				ticket.frozen = Model.error("consistency_unavailable", "No verified simulation tick arrived before the deadline.")
			else:
				continue
		pending.erase(ticket)
		ticket.completed.emit(ticket.frozen)


func discard(ticket: Request) -> void:
	pending.erase(ticket)


func close() -> void:
	var closing := pending.duplicate()
	pending.clear()
	last_frame = -1
	for ticket: Request in closing:
		ticket.completed.emit(Model.error("disabled", "The MCP listener closed."))
