extends RefCounted
## Pure transformations of detached samples. A gap breaks every interval estimate.

const Analysis := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/analysis.gd")
const Values := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/analysis_values.gd")
const Model := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history_model.gd")


# Number of slots whose entire opportunity has passed. The endpoint is exclusive.
static func elapsed_slots(elapsed: float, duration: float, interval: float, cap: int) -> int:
	if elapsed < duration:
		return mini(cap, floori(elapsed / interval))
	# Ignore binary rounding noise at a decimal boundary such as 2.1 / 0.3.
	var ratio := duration / interval
	return mini(cap, maxi(1, ceili(ratio - 1e-12)))


static func info(id: String, state: Dictionary) -> Dictionary:
	return {
		"watch_id": id, "status": state.status, "reason": state.reason, "samples": state.samples,
		"missed": state.missed, "scope": state.scope, "duration_seconds": state.duration_seconds,
		"interval_seconds": state.interval_seconds, "max_samples": state.max_samples,
		"memory_limit_bytes": state.memory_limit_bytes, "unique_ticks": state.ticks.size(),
		"session_context": state.context,
	}


static func sample(doc: Dictionary) -> Dictionary:
	var diagnosis := Analysis.diagnose(doc, {})
	if diagnosis.has("error"):
		return diagnosis
	var findings := []
	for record in diagnosis.result.records:
		if record.kind == "finding":
			findings.append(record)
	var states := {}
	var metrics := []
	for node in doc.nodes:
		if node.get("ports") == null:
			continue
		states[node.id] = {"paused": node.get("paused"), "processing": node.get("settings", {}).get("processing")}
		for port in node.ports:
			metrics.append({
				"node_id": node.id, "port_id": port.id, "resource": port.resource,
				"values": {"count": port.count, "required": port.required, "production": port.production},
				"metrics": port.metrics,
			})
	var row := {
		"kind": "sample", "tick": doc.tick, "captured_at": doc.captured_at,
		"monotonic_ms": doc.monotonic_ms, "sim_time": doc.get("sim_time"), "speed": doc.get("time_multiplier"),
		"findings": findings, "rule_limits": diagnosis.result.get("limits_hit", []),
		"rule_coverage": diagnosis.result.get("coverage"), "states": states, "metrics": metrics,
	}
	return {"result": {"row": row, "cost": Model.charge(row) + 128}}


static func _states(row: Dictionary, activity: Dictionary) -> void:
	for node in row.states:
		var flags: Dictionary = row.states[node]
		if flags.processing == null:
			continue
		if not activity.has(node):
			activity[node] = {
				"kind": "process_observation", "node_id": node, "first_tick": row.tick, "observed_samples": 0,
				"processing_samples": 0, "idle_samples": 0, "paused_samples": 0, "unknown_pause_samples": 0,
			}
		var record: Dictionary = activity[node]
		record.observed_samples += 1
		if flags.paused == null:
			record.unknown_pause_samples += 1
		elif flags.paused:
			record.paused_samples += 1
		elif flags.processing:
			record.processing_samples += 1
		else:
			record.idle_samples += 1
		record.last_tick = row.tick


static func _stock(row: Dictionary) -> Dictionary:
	var result := {}
	for port in row.metrics:
		var metric: Dictionary = port.metrics.get("count", {})
		if metric.get("kind") != "stock" or not metric.get("unit"):
			continue
		var paused = row.states[port.node_id].paused
		if not paused is bool or paused:
			continue
		var value = port.values.get("count")
		if metric.state == "exact_integer":
			value = metric.exact.to_int()
		elif metric.state != "observed" or (not value is int and not value is float):
			continue
		result[[port.node_id, port.port_id, port.resource, metric.unit]] = value
	return result


static func _trends(prev: Dictionary, row: Dictionary, old: Dictionary, current: Dictionary, trends: Dictionary) -> void:
	if prev.is_empty() or row.tick <= prev.tick or row.monotonic_ms <= prev.monotonic_ms:
		return
	if row.speed == null or row.speed != prev.speed or row.speed <= 0:
		return
	if row.sim_time == null or prev.sim_time == null or row.sim_time <= prev.sim_time:
		return
	for key in current:
		if not old.has(key):
			continue
		if not trends.has(key):
			trends[key] = {
				"kind": "stock_observation", "node_id": key[0], "port_id": key[1],
				"resource": key[2], "unit": key[3], "first_tick": prev.tick,
				"increased": 0, "decreased": 0, "unchanged": 0,
			}
		var direction := Values.order(current[key], old[key])
		var item: Dictionary = trends[key]
		item["increased" if direction > 0 else ("decreased" if direction < 0 else "unchanged")] += 1
		item.last_tick = row.tick


static func _measurement_records(row: Dictionary, records: Array) -> void:
	var record := row.duplicate()
	for key in ["findings", "metrics", "states"]:
		record.erase(key)
	records.append(record)
	if row.kind != "sample":
		return
	for id in row.states:
		var flags := {"kind": "node_state", "tick": row.tick, "node_id": id}
		flags.merge(row.states[id])
		records.append(flags)
	for metric in row.metrics:
		var measurement := {"kind": "measurement", "tick": row.tick}
		measurement.merge(metric)
		records.append(measurement)


static func _append_sorted(records: Array, values: Dictionary) -> void:
	var keys := values.keys()
	if not keys.is_empty() and keys[0] is Array:
		keys.sort_custom(func(a: Array, b: Array) -> bool:
			for i in a.size():
				if a[i] != b[i]:
					return false if a[i] == null else (true if b[i] == null else a[i] < b[i])
			return false)
	else:
		keys.sort()
	for key in keys:
		records.append(values[key])


static func report(details: Dictionary, rows: Array, findings_only: bool) -> Dictionary:
	var output := details.duplicate()
	var limits := []
	if details.missed:
		limits.append("sample_gaps")
	if details.status == "running":
		limits.append("in_progress")
	elif details.reason not in ["sample_limit", "duration"] and details.reason != null:
		limits.append(details.reason)
	var records := []
	var counts := {}
	var latest := {}
	var activity := {}
	var trends := {}
	var restrictions := {}
	var prev := {}
	var old_stock := {}
	output.observed_from = null
	output.observed_until = null
	for row in rows:
		if not findings_only:
			_measurement_records(row, records)
		if row.kind != "sample":
			prev = {}
			old_stock = {}
			continue
		if output.observed_from == null:
			output.observed_from = row.captured_at
		output.observed_until = row.captured_at
		if findings_only:
			_states(row, activity)
			var stock := _stock(row)
			_trends(prev, row, old_stock, stock, trends)
			prev = row
			old_stock = stock
			for rule in row.rule_limits:
				restrictions[rule] = restrictions.get(rule, 0) + 1
			var seen := {}
			for finding in row.findings:
				var key := Analysis.finding_identity(finding)
				if not seen.has(key):
					counts[key] = counts.get(key, 0) + 1
					seen[key] = true
				latest[key] = finding
	if findings_only:
		_append_sorted(records, activity)
		_append_sorted(records, trends)
		for key in latest:
			var finding: Dictionary = latest[key].duplicate()
			finding.observed_samples = counts[key]
			finding.successful_samples = details.samples
			records.append(finding)
		var rules := restrictions.keys()
		rules.sort()
		limits.append_array(rules)
		output.samples_with_rule_limit = restrictions
	output.records = records
	output.limits_hit = limits
	output.complete = limits.is_empty()
	return {"result": output}
