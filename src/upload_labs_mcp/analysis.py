"""Reproducible differences and evidence-based findings on captured game data."""

from collections import Counter
from math import isfinite
from typing import Any

from .contracts import MAX_GODOT_INT, MAX_SAFE_INT, MIN_GODOT_INT, Scope
from .graph_analysis import AnalysisError, GraphIndex, Row, endpoint, link, port_ref, query_graph_data

__all__ = ["AnalysisError", "GraphIndex", "compare_data", "diagnose_data", "query_graph_data"]


def _context(snapshot: Row) -> Row:
    return {
        k: snapshot[k]
        for k in ("snapshot_id", "session_id", "desktop_id", "tick", "captured_at", "phase")
        if k in snapshot
    }


def _scope_key(snapshot: Row) -> Row:
    try:
        return Scope.model_validate(snapshot.get("scope", {})).wire()
    except ValueError as exc:
        raise AnalysisError("incompatible_snapshot", "Use the same selection and capture options.") from exc


def check_compatible(before: Row, after: Row) -> None:
    for key in ("session_id", "desktop_id"):
        if not before.get(key) or before[key] != after.get(key):
            raise AnalysisError("stale_session", f"Snapshots have different or missing {key}.")
    for key in ("schema_version", "phase", "game_version"):
        if before.get(key) != after.get(key):
            raise AnalysisError("incompatible_snapshot", f"Snapshot {key} must match.")
    if _scope_key(before) != _scope_key(after):
        raise AnalysisError("incompatible_snapshot", "Use the same selection and capture options.")
    if any(before[k] > after[k] for k in ("tick", "monotonic_ms") if k in before and k in after):
        raise AnalysisError("incompatible_snapshot", "The baseline must be the earlier snapshot.")


def _field(obj: Row, key: str) -> Row:
    if key not in obj:
        return {"state": "absent"}
    return {"state": "unavailable"} if obj[key] is None else {"state": "observed", "value": obj[key]}


def _metric(port: Row, name: str) -> Row:
    observed = _field(port, name)
    metadata = port.get("metrics", {}).get(name)
    return {**observed, **{k: v for k, v in metadata.items() if k != "value"}} if metadata else observed


def _number(observation: Row) -> int | float | None:
    value = observation.get("value")
    if observation["state"] == "observed":
        if type(value) is int:
            if abs(value) > (1 << 53) - 1:
                raise AnalysisError(
                    "invalid_measurement", "Use an exact_integer string for large integer measurements."
                )
            return value
        if type(value) is float and isfinite(value):
            return value
    if observation["state"] == "exact_integer" and isinstance(observation.get("exact"), str):
        return int(observation["exact"])
    return None


def _json_number(value: int | float) -> Any:
    if isinstance(value, int) and abs(value) > (1 << 53) - 1:
        return {"state": "exact_integer", "exact": str(value)}
    return value if isfinite(value) else {"state": "non_finite"}


def _delta(old: int | float, new: int | float) -> Any:
    if isinstance(old, int) != isinstance(new, int):
        real, integer = (old, new) if isinstance(old, float) else (new, old)
        if isinstance(real, float) and real.is_integer() and MIN_GODOT_INT <= real <= MAX_GODOT_INT:
            return _json_number(int(new) - int(old))
        if abs(integer) > MAX_SAFE_INT:
            return {"state": "precision_lost"}
    return _json_number(new - old)


def _changed(rows: list[Row], kind: str, obj_id: Row, left: Row, right: Row, keys) -> None:
    for key in keys:
        a, b = _field(left, key), _field(right, key)
        if a != b:
            rows.append({"kind": kind, **obj_id, "field": key, "before": a, "after": b})


def _compare_fields(a: Row, b: Row, rows: list[Row]) -> None:
    point = {"node_id": a["id"]}
    _changed(rows, "node_changed", point, a, b, ("type", "category", "name"))
    _changed(rows, "state_changed", point, a, b, ("paused",))
    for field in ("settings", "upgrade"):
        left = a.get(field) or {}
        right = b.get(field) or {}
        _changed(rows, field + "_changed", point, left, right, sorted(left.keys() | right.keys()))
    a_detail, b_detail = isinstance(a.get("ports"), list), isinstance(b.get("ports"), list)
    if a_detail != b_detail:
        rows.append({"kind": "port_coverage_changed", **point, "before": a_detail, "after": b_detail})
        return
    old_ports = {p["id"]: p for p in a.get("ports") or ()}
    new_ports = {p["id"]: p for p in b.get("ports") or ()}
    for key in sorted(old_ports.keys() ^ new_ports.keys()):
        rows.append({"kind": "port_added" if key in new_ports else "port_removed", **point, "port_id": key})
    for key in sorted(old_ports.keys() & new_ports.keys()):
        ref = {**point, "port_id": key}
        left, right = old_ports[key], new_ports[key]
        _changed(rows, "port_changed", ref, left, right, ("resource", "name", "direction", "role"))
        if "active_targets" in left and "active_targets" in right:
            old_active = {endpoint(t) for t in left["active_targets"]}
            new_active = {endpoint(t) for t in right["active_targets"]}
            for target in sorted(old_active ^ new_active):
                rows.append(
                    {
                        "kind": "routing_changed",
                        **ref,
                        "target": port_ref(target),
                        "active": target in new_active,
                    }
                )
        for metric in ("count", "production", "required"):
            old, new = _metric(left, metric), _metric(right, metric)
            if old != new:
                row = {"kind": "measurement_changed", **ref, "metric": metric, "before": old, "after": new}
                a_value, b_value = _number(old), _number(new)
                if old.get("unit") == new.get("unit") and a_value is not None and b_value is not None:
                    row["delta"] = _delta(a_value, b_value)
                rows.append(row)


def compare_data(before: Row, after: Row) -> Row:
    """Compare two captures of equivalent scope. Presence changes are local to that scope."""
    check_compatible(before, after)
    left, right = GraphIndex(before), GraphIndex(after)
    rows: list[Row] = []
    for key in sorted(left.nodes.keys() ^ right.nodes.keys()):
        rows.append(
            {
                "kind": "node_added" if key in right.nodes else "node_removed",
                "node_id": key,
                "name": (right.nodes if key in right.nodes else left.nodes)[key]["name"],
            }
        )
    for key in sorted(left.nodes.keys() & right.nodes.keys()):
        if (key in left.external) != (key in right.external):
            rows.append({"kind": "membership_changed", "node_id": key, "selected": key in right.members})
        _compare_fields(left.nodes[key], right.nodes[key], rows)
    # Include physical cross-scope references from detailed ports even when summaries were omitted.
    old = Counter(left.edges) | Counter(left.boundary)
    new = Counter(right.edges) | Counter(right.boundary)
    for kind, changes in (("connection_added", new - old), ("connection_removed", old - new)):
        for edge, count in sorted(changes.items()):
            missing = left if kind == "connection_added" else right
            endpoints = {edge[0][0], edge[1][0]}
            visible = bool(endpoints & missing.detailed_nodes) or endpoints <= missing.members
            rows.append(
                {
                    "kind": kind,
                    **link(edge),
                    "occurrences": count,
                    "visibility_limited": bool(missing.scoped) and not visible,
                }
            )

    old_groups = {g["id"]: g for g in before.get("groups", ())}
    new_groups = {g["id"]: g for g in after.get("groups", ())}
    for key in sorted(old_groups.keys() | new_groups.keys()):
        a, b = old_groups.get(key, {}), new_groups.get(key, {})
        if not a or not b:
            rows.append(
                {"kind": "group_added" if b else "group_removed", "group_id": key, "name": (b or a)["name"]}
            )
        elif a["name"] != b["name"]:
            rows.append({"kind": "group_renamed", "group_id": key, "before": a["name"], "after": b["name"]})
        old_members, new_members = set(a.get("members", ())), set(b.get("members", ()))
        for member in sorted(old_members ^ new_members):
            rows.append(
                {
                    "kind": "group_member_added" if member in new_members else "group_member_removed",
                    "group_id": key,
                    "node_id": member,
                }
            )
    for finding in _compare_findings(left, right):
        if finding.get("change") != "persisted":
            rows.append({**finding, "kind": "finding_changed"})
    counts = dict(sorted(Counter(row["kind"] for row in rows).items()))
    return {"before": _context(before), "after": _context(after), "counts": counts, "records": rows}


def _finding(
    rule: str,
    severity: str,
    node: Row,
    port: Row | None,
    evidence: Row,
    calculation: str,
    limitation: str,
    verify: str,
) -> Row:
    return {
        "kind": "finding",
        "rule": rule,
        "severity": severity,
        "node_id": node["id"],
        "port_id": port["id"] if port else None,
        "resource": port.get("resource") if port else None,
        "evidence": evidence,
        "calculation": calculation,
        "limitation": limitation,
        "verify_in_game": verify,
    }


def _process_gate(port: Row) -> tuple[Row, Row, int | float, int | float] | None:
    count, required = _metric(port, "count"), _metric(port, "required")
    available, needed = _number(count), _number(required)
    if (
        not count.get("unit")
        or count["unit"] != required.get("unit")
        or available is None
        or needed is None
        or available < 0
        or needed <= 0
    ):
        return None
    return count, required, available, needed


def _findings(idx: GraphIndex) -> tuple[list[Row], Row, list[str]]:
    rows = []
    coverage = dict(
        selected_nodes=len(idx.members),
        detailed_nodes=0,
        verified_process_inputs=0,
        eligible_process_inputs=0,
        testable_process_inputs=0,
        unsupported_process_inputs=0,
        unverified_input_ports=0,
    )
    limits = set()
    for key in sorted(idx.members):
        node = idx.nodes[key]
        if not isinstance(node.get("paused"), bool):
            limits.add("node_state_unavailable")
        if node.get("paused") is True:
            rows.append(
                _finding(
                    "node_paused",
                    "info",
                    node,
                    None,
                    {"paused": True},
                    "The node's pause switch is on.",
                    "The player may have paused it intentionally.",
                    "Inspect the pause switch on this node.",
                )
            )
        if node.get("adapter_state") == "unsupported" or not isinstance(node.get("ports"), list):
            limits.add("missing_port_detail")
            continue
        coverage["detailed_nodes"] += 1
        for port in sorted(node["ports"], key=lambda p: p["id"]):
            if port["direction"] in ("output", "bidirectional") and "targets" in port and not port["targets"]:
                rows.append(
                    _finding(
                        "unused_output",
                        "info",
                        node,
                        port,
                        {"physical_targets": 0},
                        "No physical wire leaves this output.",
                        "This output can be optional.",
                        "Inspect the outgoing wires and the intended use of this port.",
                    )
                )
            if port["direction"] in ("input", "bidirectional") and "source" in port:
                source = port["source"]
                if source is None:
                    rows.append(
                        _finding(
                            "unconnected_input",
                            "info",
                            node,
                            port,
                            {"source": None},
                            "The input has no external wire.",
                            "It can be optional or internally supplied.",
                            "Check the recipe and this port's internal or external suppliers.",
                        )
                    )
                elif idx.nodes.get(source["node_id"], {}).get("paused") is True:
                    rows.append(
                        _finding(
                            "paused_supplier",
                            "info",
                            node,
                            port,
                            {"supplier": source, "supplier_paused": True},
                            "The input is wired to a paused node.",
                            "Buffered stock or other supplies may sustain the consumer.",
                            "Inspect pause state and stock at both endpoints.",
                        )
                    )
                elif not isinstance(idx.nodes.get(source["node_id"], {}).get("paused"), bool):
                    limits.add("supplier_state_unavailable")
            if port.get("role") != "process_input":
                if port["direction"] in ("input", "bidirectional"):
                    coverage["unverified_input_ports"] += 1
                    limits.add("unverified_input_mechanics")
                continue
            coverage["verified_process_inputs"] += 1
            if idx.snapshot.get("phase") != "post_tick":
                limits.add("unverified_tick_phase")
                continue
            if node.get("paused") is not False:
                continue
            coverage["eligible_process_inputs"] += 1
            gate = _process_gate(port)
            if gate is None:
                coverage["unsupported_process_inputs"] += 1
                limits.add("process_gate_not_testable")
                continue
            coverage["testable_process_inputs"] += 1
            count, required, available, needed = gate
            if available >= needed:
                continue
            processing = node.get("settings", {}).get("processing")
            rows.append(
                _finding(
                    "process_input_shortfall",
                    "warning" if processing is False else "info",
                    node,
                    port,
                    {
                        "count": count,
                        "required": required,
                        "source": port.get("source"),
                        "processing": processing,
                    },
                    "The observed count is below the positive requirement for one process portion.",
                    "This is the post-tick gate at this instant. A recent successful cycle can consume stock.",
                    "Observe consecutive process ticks and check this resource at its supplier.",
                )
            )
    return rows, coverage, sorted(limits)


def _budget_limits(budget: Row | None) -> Row | None:
    if budget is None:
        return None
    if not isinstance(budget, dict):
        raise AnalysisError("bad_request", "Expected a budget with currency and amount.")
    limits = budget
    if set(budget) == {"currency", "amount"} and isinstance(budget.get("currency"), str):
        limits = {budget["currency"]: budget["amount"]}
    if not limits or any(
        not isinstance(k, str)
        or not k
        or type(v) not in (int, float)
        or (type(v) is float and not isfinite(v))
        or v < 0
        for k, v in limits.items()
    ):
        raise AnalysisError("bad_request", "Budgets must specify a currency and a finite nonnegative amount.")
    return limits


def _candidates(snapshot: Row, limits: Row | None) -> list[Row]:
    rows = []
    for node in snapshot["nodes"]:
        upgrade = node.get("upgrade")
        if (
            not upgrade
            or upgrade.get("basis") != "processor_base_clock"
            or upgrade.get("action") != "upgrade_component"
        ):
            continue
        required = (
            "currency",
            "cost",
            "unit",
            "affordable",
            "level",
            "next_level",
            "max_level",
            "next_base_speed",
            "current_base_speed",
        )
        if not all(key in upgrade for key in required):
            continue
        amount = upgrade["cost"]
        currency = upgrade["currency"]
        nominal = [upgrade["current_base_speed"], upgrade["next_base_speed"]]
        if (
            type(amount) not in (float, int)
            or not isfinite(amount)
            or amount < 0
            or not currency
            or upgrade["affordable"] is not True
            or upgrade["unit"] != "Hz"
            or upgrade["next_level"] != upgrade["level"] + 1
            or upgrade["next_level"] > upgrade["max_level"]
            or any(type(v) not in (float, int) or not isfinite(v) for v in nominal)
            or nominal[0] <= 0
            or nominal[1] <= nominal[0]
        ):
            continue
        if limits is not None and (currency not in limits or amount > limits[currency]):
            continue
        rows.append(
            {
                **upgrade,
                "kind": "candidate",
                "node_id": node["id"],
                "goal": "increase_processor_base_clock",
                "nominal_gain": nominal[1] - nominal[0],
                "constraint_effect": "unverified",
                "limitation": "Clock gain is nominal. Heat, threads, modules and downstream limits affect actual throughput.",
                "verify_in_game": "Check the next component price and base clock in the processor's upgrade panel.",
            }
        )
    # Compare like currencies and effects; no unit conversion or profit model.
    return sorted(rows, key=lambda r: (r["currency"], -r["nominal_gain"], r["cost"], r["node_id"]))


def finding_identity(row: Row) -> tuple:
    supplier = row["evidence"].get("supplier")
    gate_unit = (
        row["evidence"].get("count", {}).get("unit") if row["rule"] == "process_input_shortfall" else None
    )
    return (
        row["rule"],
        row["node_id"],
        row["port_id"],
        row["resource"],
        endpoint(supplier) if supplier else None,
        gate_unit,
    )


def _still_testable(idx: GraphIndex, finding: Row) -> bool:
    key, pid, rule = finding["node_id"], finding["port_id"], finding["rule"]
    if key not in idx.members:
        return False
    node = idx.nodes[key]
    if rule == "node_paused":
        return isinstance(node.get("paused"), bool)
    port = idx.ports.get((key, pid))
    if (
        node.get("adapter_state") == "unsupported"
        or port is None
        or port.get("resource") != finding["resource"]
    ):
        return False
    if rule == "process_input_shortfall":
        gate = _process_gate(port)
        return (
            idx.snapshot.get("phase") == "post_tick"
            and port.get("role") == "process_input"
            and node.get("paused") is False
            and gate is not None
            and gate[0]["unit"] == finding["evidence"]["count"]["unit"]
        )
    if rule == "unused_output":
        return port["direction"] in ("output", "bidirectional") and "targets" in port
    if port["direction"] not in ("input", "bidirectional") or "source" not in port:
        return False
    if rule == "paused_supplier" and port["source"] == finding["evidence"]["supplier"]:
        supplier = idx.nodes.get(port["source"]["node_id"], {})
        return isinstance(supplier.get("paused"), bool)
    return rule in ("paused_supplier", "unconnected_input")


def _compare_findings(left: GraphIndex, right: GraphIndex, findings: list[Row] | None = None) -> list[Row]:
    previous = {finding_identity(r): r for r in _findings(left)[0]}
    if findings is None:
        findings, _, _ = _findings(right)
    for record in findings:
        if previous.pop(finding_identity(record), None):
            record["change"] = "persisted"
        else:
            record["change"] = "appeared" if _still_testable(left, record) else "newly_observed"
    for record in previous.values():
        change = "resolved" if _still_testable(right, record) else "no_longer_observable"
        findings.append({**record, "change": change, "context": _context(left.snapshot)})
    return findings


def diagnose_data(snapshot: Row, *, budget: Row | None = None, before: Row | None = None) -> Row:
    """Return observable findings and supported next-level options for this capture."""
    if before is not None:
        check_compatible(before, snapshot)
    current = GraphIndex(snapshot)
    findings, coverage, limits = _findings(current)
    if before is not None:
        findings = _compare_findings(GraphIndex(before), current, findings)
    candidates = _candidates(snapshot, _budget_limits(budget))
    return {
        "context": _context(snapshot),
        "baseline": _context(before) if before is not None else None,
        "complete": not limits,
        "limits_hit": limits,
        "coverage": coverage,
        "counts": {"findings": len(findings), "candidates": len(candidates)},
        "records": findings + candidates,
    }
