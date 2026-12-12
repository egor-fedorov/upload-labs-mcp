"""Labeled, deterministic cases for graph analysis. These tests run without the game."""

import copy
import unittest

from upload_labs_mcp.analysis import AnalysisError, GraphIndex, compare_data, diagnose_data, query_graph_data
from upload_labs_mcp.history import History


def ref(node, port):
    return {"node_id": node, "port_id": port}


def game_node(key):
    return {
        "id": key,
        "name": f"Node {key}",
        "type": "process",
        "category": "field",
        "ports": [],
        "paused": False,
    }


def port(node, key, direction, resource="chips"):
    for existing in node["ports"]:
        if existing["id"] == key:
            return existing
    result = {
        "id": key,
        "name": key,
        "direction": direction,
        "resource": resource,
        "source": None,
        "targets": [],
        "count": 0,
        "production": None,
        "required": None,
    }
    node["ports"].append(result)
    return result


def make_graph(keys, edges=(), external=()):
    nodes = {key: game_node(key) for key in keys}
    wires = []
    for src, out, dst, inp in edges:
        sender, receiver = port(nodes[src], out, "output"), port(nodes[dst], inp, "input")
        a, b = ref(src, out), ref(dst, inp)
        sender["targets"].append(b)
        receiver["source"] = a
        wires.append({"from": a, "to": b})
    return {
        "schema_version": 1,
        "game_version": "3.0.16",
        "scope": {"categories": ["field"], "include_neighbors": True},
        "session_id": "game",
        "desktop_id": "desktop",
        "snapshot_id": "baseline",
        "tick": 15,
        "monotonic_ms": 1000,
        "captured_at": "2026-12-01T10:00:00Z",
        "phase": "post_tick",
        "nodes": list(nodes.values()),
        "external_node_ids": list(external),
        "connections": wires,
        "groups": [],
    }


def records(data, kind):
    return [r for r in data["records"] if r["kind"] == kind]


def findings(snapshot, **kwargs):
    return {f["rule"]: f for f in records(diagnose_data(snapshot, **kwargs), "finding")}


class GraphQueries(unittest.TestCase):
    def setUp(self):
        self.graph = make_graph(
            "ABCDEIJ",
            [
                ("A", "o", "B", "i"),
                ("B", "o", "C", "i"),
                ("B", "o", "D", "i"),
                ("C", "o", "B", "i2"),
                ("E", "o", "E", "i"),
                ("I", "o", "A", "i"),
            ],
            external=["I"],
        )
        self.index = GraphIndex(self.graph)

    def query(self, mode, **kwargs):
        return query_graph_data(self.graph, mode, index=self.index, **kwargs)

    def test_components_and_directional_topology(self):
        result = self.query("topology")
        self.assertTrue(result["complete"])
        components = {(r["component_id"], r["node_id"]) for r in records(result, "component_member")}
        self.assertEqual(components, {("A", n) for n in "ABCD"} | {("E", "E"), ("J", "J")})
        self.assertEqual({r["node_id"] for r in records(result, "cycle_member")}, {"B", "C", "E"})
        self.assertEqual(records(result, "fanout")[0]["observed_wires"], 2)
        self.assertEqual(records(result, "branch")[0]["node_id"], "B")
        self.assertEqual(
            records(result, "isolated_in_selection"), [{"kind": "isolated_in_selection", "node_id": "J"}]
        )
        subset = self.query("topology", max_edges=1)
        self.assertFalse(subset["complete"])
        self.assertFalse(records(subset, "component_member"))
        self.assertFalse(records(subset, "isolated_in_selection"))

    def test_search_boundary_and_detail(self):
        summary = self.query("summary")
        self.assertEqual(
            (summary["selected_nodes"], summary["external_nodes"], summary["external_suppliers"]), (6, 1, 1)
        )
        self.assertEqual(records(self.query("boundary"), "boundary")[0]["direction"], "incoming")
        self.assertEqual(
            records(
                self.query("search", text="nOdE b", category="field", node_type="process", resource="chips"),
                "node",
            )[0]["id"],
            "B",
        )
        hit = self.query("search", max_nodes=2)
        self.assertFalse(hit["complete"])
        self.assertEqual(len(hit["records"]), 2)
        batch = self.query("nodes", node_ids=["B", "A", "B"], max_edges=1)
        self.assertEqual([r["id"] for r in records(batch, "node")], ["B", "A"])
        self.assertEqual(len(records(batch, "port_target")), 1)
        self.assertIn("max_edges", batch["limits_hit"])
        self.assertNotIn("targets", records(batch, "port")[0])
        self.index.nodes["B"]["kind"] = "custom"
        self.index.nodes["B"]["ports"][0].update(kind="custom", node_id="A")
        extended = self.query("nodes", node_ids=["B"])
        self.assertEqual(records(extended, "node")[0]["id"], "B")
        self.assertEqual(records(extended, "port")[0]["node_id"], "B")

    def test_compact_boundary_coverage_and_external_references(self):
        graph = make_graph("AB")
        graph["scope"]["include_neighbors"] = False
        p = port(graph["nodes"][0], "in", "input")
        p["source"] = ref("outside", "out")
        boundary = query_graph_data(graph, "boundary")
        self.assertTrue(boundary["complete"])
        self.assertEqual(boundary["records"][0]["from"], ref("outside", "out"))
        traced = query_graph_data(graph, "trace", node_id="A", direction="upstream")
        self.assertIn("selection_boundary", traced["limits_hit"])
        self.assertTrue(query_graph_data(graph, "path", node_id="A", target_id="outside")["found"])
        self.assertIsNone(query_graph_data(graph, "path", node_id="A", target_id="missing")["found"])
        self.assertIsNone(query_graph_data(graph, "path", node_id="A", target_id="B")["found"])
        del graph["nodes"][1]["ports"]
        self.assertIn("boundary_not_captured", query_graph_data(graph, "boundary")["limits_hit"])
        self.assertIn("ports_not_captured", query_graph_data(graph, "search", resource="chips")["limits_hit"])

    def test_witness_path_limits_and_unknown_internal_route(self):
        path = self.query("path", node_id="A", target_id="D", direction="downstream")
        self.assertTrue(path["found"])
        self.assertEqual([r["to"]["node_id"] for r in path["records"]], ["B", "D"])
        reverse = self.query("path", node_id="D", target_id="A", direction="upstream")
        self.assertTrue(reverse["found"])
        self.assertEqual(reverse["records"][0]["from"]["node_id"], "B")
        missing = self.query("path", node_id="J", target_id="A")
        self.assertIs(missing["found"], False)
        limited = self.query("path", node_id="A", target_id="D", direction="downstream", max_depth=1)
        self.assertIsNone(limited["found"])
        self.assertIn("max_depth", limited["limits_hit"])
        same_resource = self.query("trace", node_id="A", direction="downstream", resource="chips")
        self.assertEqual([r["to"]["node_id"] for r in records(same_resource, "connection")], ["B"])
        self.assertIn("unverified_internal_route", same_resource["limits_hit"])
        self.assertEqual(
            same_resource, self.query("trace", node_id="A", direction="downstream", resource="chips")
        )

    def test_requests_and_scope_are_bounded(self):
        for args in ({"max_depth": 13}, {"max_nodes": 501}, {"max_edges": True}):
            with self.assertRaisesRegex(AnalysisError, "must be an integer"):
                self.query("summary", **args)
        with self.assertRaisesRegex(AnalysisError, "outside this snapshot"):
            self.query("nodes", node_ids=["missing"])
        with self.assertRaisesRegex(AnalysisError, "another snapshot"):
            query_graph_data(self.graph.copy(), "summary", index=self.index)
        subset = self.query("trace", node_id="B", direction="downstream", max_nodes=1)
        self.assertFalse(subset["complete"])
        self.assertLessEqual(subset["visited_nodes"], 1)

    def test_long_chain_uses_bounded_iteration(self):
        keys = [str(x) for x in range(1500)]
        graph = make_graph(keys, [(a, "o", b, "i") for a, b in zip(keys, keys[1:])])
        limited = query_graph_data(graph, "topology", max_nodes=500)
        self.assertFalse(limited["complete"])
        self.assertLessEqual(limited["examined_nodes"], 500)


class ResourceMaps(unittest.TestCase):
    def test_selected_ports_connections_and_transfer_eligibility(self):
        graph = make_graph(
            "ABX",
            [
                ("X", "supply", "A", "i"),
                ("A", "out", "B", "i"),
                ("B", "out", "A", "i2"),
                ("A", "out", "X", "consume"),
                ("A", "out", "X", "another"),
            ],
            external=["X"],
        )
        a = graph["nodes"][0]
        port(a, "unused", "bidirectional", "modded-resource")
        port(a, "out", "output")["active_targets"] = [ref("B", "i")]
        # A compact external node has a display name but no port inventory.
        del graph["nodes"][2]["ports"]
        overview = query_graph_data(graph, "resources")
        self.assertTrue(overview["complete"])
        chips, modded = overview["records"]
        self.assertEqual(
            chips,
            {
                "kind": "resource",
                "resource": "chips",
                "ports": 5,
                "input_ports": 3,
                "output_ports": 2,
                "incoming_connections": 1,
                "internal_connections": 2,
                "outgoing_connections": 2,
            },
        )
        self.assertEqual((modded["ports"], modded["input_ports"], modded["output_ports"]), (1, 1, 1))
        self.assertEqual(modded["internal_connections"], 0)
        details = query_graph_data(graph, "resources", resource="chips")
        wires = records(details, "connection")
        self.assertEqual(len(wires), 5)
        (incoming,) = [w for w in wires if w["direction"] == "incoming"]
        self.assertEqual(incoming["resource_basis"], "target")
        self.assertEqual(incoming["from"], {**ref("X", "supply"), "node_name": "Node X", "port_name": None})
        self.assertIsNone(incoming["transfer_eligible"])
        self.assertTrue(any(w["resource_basis"] == "both" and w["transfer_eligible"] for w in wires))
        self.assertTrue(all(w["transfer_eligible"] is False for w in wires if w["direction"] == "outgoing"))
        # Recover boundary edges from selected port references when external nodes are omitted.
        graph["scope"]["include_neighbors"] = False
        graph["nodes"].pop()
        graph["external_node_ids"].clear()
        graph["connections"] = [
            w for w in graph["connections"] if "X" not in (w["from"]["node_id"], w["to"]["node_id"])
        ]
        hidden = query_graph_data(graph, "resources", resource="chips")
        self.assertTrue(hidden["complete"])
        self.assertEqual(records(hidden, "resource"), [chips])
        self.assertEqual(len(records(hidden, "connection")), len(wires))

    def test_incomplete_classification_and_query_limits(self):
        graph = make_graph("AB", [("A", "out", "B", "in"), ("A", "out", "B", "in2")])
        graph["nodes"][1]["ports"][0]["resource"] = "water"
        result = query_graph_data(graph, "resources", resource="chips")
        self.assertFalse(result["complete"])
        self.assertEqual(result["limits_hit"], ["resource_conflict"])
        self.assertEqual(result["unclassified_connections"], 1)
        self.assertEqual(len(records(result, "connection")), 1)
        result = query_graph_data(graph, "resources", max_nodes=1)
        self.assertEqual(result["limits_hit"], ["max_nodes"])
        self.assertEqual(result["records"][0]["outgoing_connections"], 0)
        result = query_graph_data(graph, "resources", max_edges=1)
        self.assertEqual(result["examined_edges"], 1)
        self.assertIn("max_edges", result["limits_hit"])
        for node in graph["nodes"]:
            del node["ports"]
        compact = query_graph_data(graph, "resources", resource="chips")
        self.assertFalse(compact["complete"])
        self.assertEqual(compact["records"], [])
        self.assertEqual(compact["limits_hit"], ["ports_not_captured", "unknown_resource"])
        self.assertEqual(compact["unclassified_connections"], 2)

    def test_many_wires_continue_from_retained_page(self):
        graph = make_graph("AX", [("A", "o", "X", f"in{i}") for i in range(120)], external=["X"])
        data = query_graph_data(graph, "resources", resource="chips")
        store = History()
        page = store.page(data)
        self.assertIsNotNone(page["next_cursor"])
        combined = list(page["records"])
        while cursor := page["next_cursor"]:
            page = store.page(cursor=cursor)
            combined.extend(page["records"])
        self.assertEqual(combined, data["records"])


class SnapshotComparisons(unittest.TestCase):
    def test_difference_separates_membership_links_and_metrics(self):
        a = make_graph("AB", [("A", "out", "B", "in")])
        a["groups"] = [{"id": "g", "name": "Field", "members": ["A"]}]
        b = copy.deepcopy(a)
        b["nodes"][0]["settings"] = {"overclock": 2}
        b["nodes"][0]["paused"] = True
        b["nodes"][1]["ports"][0]["count"] = 3.5
        b["nodes"][1]["ports"][0]["source"] = None
        b["nodes"][0]["ports"][0]["targets"].clear()
        b["connections"].clear()
        b["nodes"].append(game_node("C"))
        b["groups"][0] = {"id": "g", "name": "New", "members": ["C"]}
        diff = compare_data(a, b)
        self.assertEqual(
            set(diff["counts"]),
            {
                "group_member_added",
                "group_member_removed",
                "group_renamed",
                "node_added",
                "settings_changed",
                "state_changed",
                "measurement_changed",
                "connection_removed",
                "finding_changed",
            },
        )
        self.assertEqual(records(diff, "measurement_changed")[0]["delta"], 3.5)
        self.assertEqual(compare_data(a, a)["records"], [])

    def test_wire_disappearing_with_a_group_is_not_proof_of_disconnection(self):
        full = make_graph("AB", [("A", "out", "B", "in")])
        hidden = make_graph("C")
        lost = records(compare_data(full, hidden), "connection_removed")
        self.assertTrue(lost[0]["visibility_limited"])
        added = records(compare_data(hidden, full), "connection_added")
        self.assertTrue(added[0]["visibility_limited"])
        visible = make_graph("AB")
        self.assertFalse(records(compare_data(full, visible), "connection_removed")[0]["visibility_limited"])

    def test_metric_coverage_and_exact_int(self):
        a = make_graph("AB", [("A", "out", "B", "in")])
        p = a["nodes"][0]["ports"][0]
        del p["required"]
        p["count"] = None
        p["metrics"] = {"count": {"state": "exact_integer", "exact": "9007199254740993", "unit": "bits"}}
        b = copy.deepcopy(a)
        q = b["nodes"][0]["ports"][0]
        q.update(count=1, required=None)
        q["metrics"]["count"] = {"state": "observed", "unit": "bits"}
        metrics = {row["metric"]: row for row in records(compare_data(a, b), "measurement_changed")}
        self.assertEqual(metrics["required"]["before"]["state"], "absent")
        self.assertEqual(metrics["required"]["after"]["state"], "unavailable")
        self.assertEqual(metrics["count"]["delta"], {"state": "exact_integer", "exact": "-9007199254740992"})

        q["count"] = float(1 << 53)
        self.assertEqual(records(compare_data(a, b), "measurement_changed")[0]["delta"], -1)
        self.assertEqual(records(compare_data(b, a), "measurement_changed")[0]["delta"], 1)
        q["count"] = 0.5
        delta = records(compare_data(a, b), "measurement_changed")[0]["delta"]
        self.assertEqual(delta, {"state": "precision_lost"})

    def test_implicit_defaults_in_schema_one(self):
        a = make_graph("A")
        a["scope"] = {}
        b = copy.deepcopy(a)
        b["scope"] = {"include_neighbors": False, "detail": "detailed", "radius": 0}
        self.assertEqual(compare_data(a, b)["records"], [])
        self.assertEqual(a["scope"], {})

    def test_scope_and_identity_compatibility(self):
        a = make_graph("AB")
        a["scope"]["categories"] = ["x", "y"]
        b = copy.deepcopy(a)
        b["scope"]["categories"] = ["y", "x", "y"]
        b["detail"] = "third-party extension"
        self.assertEqual(compare_data(a, b)["records"], [])
        b["scope"]["detail"] = "compact"
        with self.assertRaises(AnalysisError):
            compare_data(a, b)
        for field in ("session_id", "desktop_id", "schema_version", "phase", "game_version", "scope", "tick"):
            bad = copy.deepcopy(a)
            bad[field] = 0 if field == "tick" else {}
            with self.assertRaises(AnalysisError):
                compare_data(a, bad)


class DiagnosticCases(unittest.TestCase):
    def setUp(self):
        self.graph = make_graph("AB", [("A", "o", "B", "i")])
        self.a, self.b = self.graph["nodes"]
        self.b["settings"] = {"processing": False}
        self.input = self.b["ports"][0]
        self.input.update(
            role="process_input",
            count=4,
            required=6,
            metrics={k: {"state": "observed", "unit": "chips"} for k in ("count", "required")},
        )

    def test_confirmed_portion_and_paused_supplier(self):
        self.a["paused"] = True
        actual = findings(self.graph)
        self.assertEqual(set(actual), {"node_paused", "paused_supplier", "process_input_shortfall"})
        short = actual["process_input_shortfall"]
        self.assertEqual(short["evidence"]["required"]["unit"], "chips")
        self.assertEqual(short["resource"], "chips")
        self.assertEqual(short["severity"], "warning")
        self.assertIn("post-tick", short["limitation"])
        self.assertEqual(actual["paused_supplier"]["evidence"]["supplier"], ref("A", "o"))
        self.assertEqual(diagnose_data(self.graph), diagnose_data(self.graph))

    def test_disconnected_optional_port_and_normal_state(self):
        self.input.update(source=None, required=6, count=6)
        self.input.pop("role")
        actual = findings(self.graph)
        self.assertEqual(set(actual), {"unconnected_input"})
        self.assertEqual(actual["unconnected_input"]["severity"], "info")
        self.input["source"] = ref("A", "o")
        self.assertFalse(findings(self.graph))
        self.a["ports"][0]["targets"].clear()
        self.assertEqual(set(findings(self.graph)), {"unused_output"})

    def test_numeric_applicability(self):
        self.b["settings"]["processing"] = True
        self.assertEqual(findings(self.graph)["process_input_shortfall"]["severity"], "info")
        for replace in (
            {"role": None},
            {"count": None},
            {"required": 0},
            {"count": 7},
            {
                "metrics": {
                    "count": {"state": "observed", "unit": "other"},
                    "required": {"state": "observed", "unit": "chips"},
                }
            },
            {
                "metrics": {
                    "count": {"state": "unsupported", "unit": "chips"},
                    "required": {"state": "observed", "unit": "chips"},
                }
            },
        ):
            graph = copy.deepcopy(self.graph)
            graph["nodes"][1]["ports"][0].update(replace)
            self.assertNotIn("process_input_shortfall", findings(graph))
        self.b["paused"] = True
        self.assertNotIn("process_input_shortfall", findings(self.graph))
        self.b["paused"] = False
        self.graph["phase"] = "update_in_progress"
        self.assertNotIn("process_input_shortfall", findings(self.graph))

    def test_selected_coverage_and_unverified_mechanics(self):
        complete = diagnose_data(self.graph)
        self.assertTrue(complete["complete"])
        self.assertEqual(complete["coverage"]["testable_process_inputs"], 1)
        del self.a["ports"]
        self.a["adapter_state"] = "unsupported"
        self.input["metrics"]["required"]["unit"] = None
        unknown = port(self.b, "extra", "input")
        unknown["source"] = ref("outside", "o")
        partial = diagnose_data(self.graph)
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["records"], [])
        self.assertEqual(
            set(partial["limits_hit"]),
            {
                "missing_port_detail",
                "process_gate_not_testable",
                "supplier_state_unavailable",
                "unverified_input_mechanics",
            },
        )
        self.assertEqual(
            partial["coverage"],
            dict(
                selected_nodes=2,
                detailed_nodes=1,
                unverified_input_ports=1,
                verified_process_inputs=1,
                eligible_process_inputs=1,
                testable_process_inputs=0,
                unsupported_process_inputs=1,
            ),
        )
        self.graph["external_node_ids"].append("A")
        self.b["paused"] = True
        applicable = diagnose_data(self.graph)
        self.assertNotIn("missing_port_detail", applicable["limits_hit"])
        self.assertEqual(applicable["coverage"]["verified_process_inputs"], 1)
        self.assertEqual(applicable["coverage"]["eligible_process_inputs"], 0)

    def test_declaring_a_gate_resolved_requires_comparable_evidence(self):
        before = copy.deepcopy(self.graph)
        for field, value in (("count", -1), ("required", -1), ("required", 0), ("count", None)):
            graph = copy.deepcopy(before)
            graph["nodes"][1]["ports"][0][field] = value
            self.assertEqual(
                findings(graph, before=before)["process_input_shortfall"]["change"], "no_longer_observable"
            )
        for m in self.input["metrics"].values():
            m["unit"] = "bytes"
        changes = [
            (r["evidence"]["count"]["unit"], r["change"])
            for r in records(diagnose_data(self.graph, before=before), "finding")
        ]
        self.assertCountEqual(changes, [("bytes", "newly_observed"), ("chips", "no_longer_observable")])
        self.input["count"] = 6
        self.assertEqual(
            findings(self.graph, before=before)["process_input_shortfall"]["change"], "no_longer_observable"
        )

    def test_resolved_finding_and_nominal_budget(self):
        before = copy.deepcopy(self.graph)
        self.input["count"] = 6
        resolved = findings(self.graph, before=before)["process_input_shortfall"]
        self.assertEqual(resolved["change"], "resolved")
        self.input["role"] = None
        self.assertEqual(
            findings(self.graph, before=before)["process_input_shortfall"]["change"], "no_longer_observable"
        )
        self.input.update(role="process_input", count=4)
        for idx, node in enumerate((self.a, self.b), start=1):
            node["upgrade"] = dict(
                action="upgrade_component",
                basis="processor_base_clock",
                level=idx,
                next_level=idx + 1,
                max_level=50,
                currency="cash",
                cost=100 * idx,
                affordable=True,
                current_base_speed=256 * 2**idx,
                next_base_speed=512 * 2**idx,
                unit="Hz",
            )
        self.a["upgrade"].update(kind="custom", node_id="B", goal="custom")
        both = records(diagnose_data(self.graph, budget={"cash": 200}), "candidate")
        self.assertEqual([item["node_id"] for item in both], ["B", "A"])
        one = records(diagnose_data(self.graph, budget={"currency": "cash", "amount": 110}), "candidate")
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0]["nominal_gain"], 512)
        self.assertEqual(one[0]["constraint_effect"], "unverified")
        self.assertEqual(one[0]["goal"], "increase_processor_base_clock")
        self.assertIn("process_input_shortfall", findings(self.graph))
        self.a["upgrade"]["affordable"] = False
        self.b["upgrade"]["basis"] = "unknown"
        self.assertFalse(records(diagnose_data(self.graph), "candidate"))
        with self.assertRaises(AnalysisError):
            diagnose_data(self.graph, budget={"cash": -1})
