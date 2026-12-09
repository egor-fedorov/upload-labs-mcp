extends RefCounted
## Rules depend only on recorded observations; each finding carries its evidence and scope.

const Index := preload("graph_index.gd")
const Values := preload("analysis_values.gd")
const RULE_TEXT := {
	"node_paused": [
		"The node's pause switch is on.",
		"The player may have paused it intentionally.",
		"Inspect the pause switch on this node.",
	],
	"unused_output": [
		"No physical wire leaves this output.",
		"This output can be optional.",
		"Inspect the outgoing wires and the intended use of this port.",
	],
	"unconnected_input": [
		"The input has no external wire.",
		"It can be optional or internally supplied.",
		"Check the recipe and this port's internal or external suppliers.",
	],
	"paused_supplier": [
		"The input is wired to a paused node.",
		"Buffered stock or other supplies may sustain the consumer.",
		"Inspect pause state and stock at both endpoints.",
	],
	"process_input_shortfall": [
		"The observed count is below the positive requirement for one process portion.",
		"This is the post-tick gate at this instant. A recent successful cycle can consume stock.",
		"Observe consecutive process ticks and check this resource at its supplier.",
	],
}


static func _finding(rule: String, node: Dictionary, port: Dictionary, evidence: Dictionary, severity := "info") -> Dictionary:
	return {
		"kind": "finding", "rule": rule, "severity": severity, "node_id": node.id,
		"port_id": port.get("id"), "resource": port.get("resource"), "evidence": evidence,
		"calculation": RULE_TEXT[rule][0], "limitation": RULE_TEXT[rule][1], "verify_in_game": RULE_TEXT[rule][2],
	}


static func _process_gate(port: Dictionary) -> Dictionary:
	var count := Values.metric(port, "count")
	var required := Values.metric(port, "required")
	var available = Values.number(count)
	var needed = Values.number(required)
	if available is Dictionary:
		return available
	if needed is Dictionary:
		return needed
	if not count.get("unit") or count.unit != required.get("unit") or available == null or needed == null:
		return {}
	if available < 0 or needed <= 0:
		return {}
	return {"count": count, "required": required, "enough": Values.order(available, needed) >= 0}


static func findings(idx: Index) -> Dictionary:
	var records := []
	var reasons := {}
	var coverage := {
		"selected_nodes": idx.members.size(), "detailed_nodes": 0, "verified_process_inputs": 0,
		"eligible_process_inputs": 0, "testable_process_inputs": 0, "unsupported_process_inputs": 0,
		"unverified_input_ports": 0,
	}
	for key in Index.sorted_keys(idx.members):
		var node: Dictionary = idx.nodes[key]
		var paused = node.get("paused")
		if not paused is bool:
			reasons["node_state_unavailable"] = true
		elif paused:
			records.append(_finding("node_paused", node, {}, {"paused": true}))
		if node.get("adapter_state") == "unsupported" or not node.get("ports") is Array:
			reasons["missing_port_detail"] = true
			continue
		coverage.detailed_nodes += 1
		var ports := Index.by_id(node.ports)
		for port_id in Index.sorted_keys(ports):
			var port: Dictionary = ports[port_id]
			if port.direction in ["output", "bidirectional"] and port.has("targets") and port.targets.is_empty():
				records.append(_finding("unused_output", node, port, {"physical_targets": 0}))
			var input: bool = port.direction in ["input", "bidirectional"]
			if input and port.has("source"):
				var source = port.source
				if source == null:
					records.append(_finding("unconnected_input", node, port, {"source": null}))
				else:
					var supplier_paused = idx.nodes.get(source.node_id, {}).get("paused")
					if not supplier_paused is bool:
						reasons["supplier_state_unavailable"] = true
					elif supplier_paused:
						records.append(_finding("paused_supplier", node, port, {"supplier": source, "supplier_paused": true}))
			if port.get("role") != "process_input":
				if input:
					coverage.unverified_input_ports += 1
					reasons["unverified_input_mechanics"] = true
				continue
			coverage.verified_process_inputs += 1
			if idx.snapshot.get("phase") != "post_tick":
				reasons["unverified_tick_phase"] = true
				continue
			if not paused is bool or paused:
				continue
			coverage.eligible_process_inputs += 1
			var gate := _process_gate(port)
			if gate.has("error"):
				return gate
			if gate.is_empty():
				coverage.unsupported_process_inputs += 1
				reasons["process_gate_not_testable"] = true
				continue
			coverage.testable_process_inputs += 1
			if not gate.enough:
				var processing = node.get("settings", {}).get("processing")
				var evidence := {
					"count": gate.count, "required": gate.required,
					"source": port.get("source"), "processing": processing,
				}
				var severity := "warning" if processing is bool and not processing else "info"
				records.append(_finding("process_input_shortfall", node, port, evidence, severity))
	return {"records": records, "coverage": coverage, "limits_hit": Index.sorted_keys(reasons)}


static func identity(finding: Dictionary) -> Array:
	var supplier = finding.evidence.get("supplier")
	var unit = finding.evidence.get("count", {}).get("unit") if finding.rule == "process_input_shortfall" else null
	return [finding.rule, finding.node_id, finding.port_id, finding.resource, Index.endpoint(supplier) if supplier else null, unit]


static func _still_testable(idx: Index, finding: Dictionary) -> Variant:
	var key = finding.node_id
	if not idx.members.has(key):
		return false
	var node: Dictionary = idx.nodes[key]
	if finding.rule == "node_paused":
		return node.get("paused") is bool
	var port = idx.ports.get([key, finding.port_id])
	if node.get("adapter_state") == "unsupported" or port == null or port.get("resource") != finding.resource:
		return false
	if finding.rule == "process_input_shortfall":
		var gate := _process_gate(port)
		if gate.has("error"):
			return gate
		return (idx.snapshot.get("phase") == "post_tick" and port.get("role") == "process_input"
			and node.get("paused") is bool and not node.paused and not gate.is_empty()
			and gate.count.unit == finding.evidence.count.unit)
	if finding.rule == "unused_output":
		return port.direction in ["output", "bidirectional"] and port.has("targets")
	if port.direction not in ["input", "bidirectional"] or not port.has("source"):
		return false
	if finding.rule == "paused_supplier" and port.source == finding.evidence.supplier:
		return idx.nodes.get(port.source.node_id, {}).get("paused") is bool
	return finding.rule in ["paused_supplier", "unconnected_input"]


static func changes(left: Index, right: Index, current: Array) -> Dictionary:
	var baseline := findings(left)
	if baseline.has("error"):
		return baseline
	var previous := {}
	for record in baseline.records:
		previous[identity(record)] = record
	for record in current:
		if previous.erase(identity(record)):
			record.change = "persisted"
		else:
			var testable = _still_testable(left, record)
			if testable is Dictionary:
				return testable
			record.change = "appeared" if testable else "newly_observed"
	for record in previous.values():
		var testable = _still_testable(right, record)
		if testable is Dictionary:
			return testable
		var change := "resolved" if testable else "no_longer_observable"
		current.append(record.merged({"change": change, "context": Values.context(left.snapshot)}))
	return {"records": current}


static func _budget(budget: Variant) -> Dictionary:
	if budget == null:
		return {"limits": null}
	if not budget is Dictionary:
		return Values.failure("bad_request", "Expected a budget with currency and amount.")
	var limits: Dictionary = budget
	if limits.size() == 2 and limits.has("amount") and limits.get("currency") is String:
		limits = {}
		limits[budget.currency] = budget.amount
	var valid := not limits.is_empty()
	for key in limits:
		var amount = limits[key]
		if not key is String or not key or not Values.finite_number(amount) or amount < 0:
			valid = false
			break
	if not valid:
		return Values.failure("bad_request", "Budgets must specify a currency and a finite nonnegative amount.")
	return {"limits": limits}


static func _candidate_before(a: Dictionary, b: Dictionary) -> bool:
	if a.currency != b.currency:
		return a.currency < b.currency
	var gain := Values.order(a.nominal_gain, b.nominal_gain)
	if gain != 0:
		return gain > 0
	var cost := Values.order(a.cost, b.cost)
	if cost != 0:
		return cost < 0
	return a.node_id < b.node_id


static func _candidates(doc: Dictionary, limits: Variant) -> Array:
	var records := []
	for node in doc.nodes:
		var upgrade = node.get("upgrade")
		if not upgrade or upgrade.get("basis") != "processor_base_clock" or upgrade.get("action") != "upgrade_component":
			continue
		if not upgrade.has_all(["currency", "cost", "unit", "affordable", "level", "next_level", "max_level", "next_base_speed", "current_base_speed"]):
			continue
		if not Values.finite_number(upgrade.cost) or upgrade.cost < 0 or not upgrade.currency:
			continue
		if not upgrade.affordable is bool or not upgrade.affordable or upgrade.unit != "Hz":
			continue
		if upgrade.next_level != upgrade.level + 1 or upgrade.next_level > upgrade.max_level:
			continue
		var speed = upgrade.current_base_speed
		var next = upgrade.next_base_speed
		if not Values.finite_number(speed) or not Values.finite_number(next) or speed <= 0 or Values.order(next, speed) <= 0:
			continue
		if limits != null and (not limits.has(upgrade.currency) or Values.order(upgrade.cost, limits[upgrade.currency]) > 0):
			continue
		records.append(upgrade.merged({
			"kind": "candidate", "node_id": node.id, "goal": "increase_processor_base_clock",
			"nominal_gain": next - speed, "constraint_effect": "unverified",
			"limitation": "Clock gain is nominal. Heat, threads, modules and downstream limits affect actual throughput.",
			"verify_in_game": "Check the next component price and base clock in the processor's upgrade panel.",
		}, true))
	records.sort_custom(_candidate_before)
	return records


static func diagnose(doc: Dictionary, args: Dictionary, before: Variant = null) -> Dictionary:
	if before != null:
		var issue := Values.compatible(before, doc)
		if issue:
			return issue
	var idx := Index.new(doc)
	var observed := findings(idx)
	if observed.has("error"):
		return observed
	var rows: Array = observed.records
	if before != null:
		var compared := changes(Index.new(before), idx, rows)
		if compared.has("error"):
			return compared
	var budget := _budget(args.get("budget"))
	if budget.has("error"):
		return budget
	var candidates := _candidates(doc, budget.limits)
	return {"result": {
		"context": Values.context(doc), "baseline": Values.context(before) if before != null else null,
		"complete": observed.limits_hit.is_empty(), "limits_hit": observed.limits_hit, "coverage": observed.coverage,
		"counts": {"findings": rows.size(), "candidates": candidates.size()}, "records": rows + candidates,
	}}
