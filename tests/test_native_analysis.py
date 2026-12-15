"""Run native worker queries on the same fixtures as the 0.1.0 analysis oracle."""

import copy
import json
import random
import unittest
from pathlib import Path

from analysis_runner import run_cases
from graph_fixtures import game_node, make_graph, port, ref

ROOT = Path(__file__).resolve().parents[1]


def fixtures():
    docs = []
    cases = []

    def store(doc):
        docs.append(doc)
        return len(docs) - 1

    def query(doc, mode, **kwargs):
        cases.append({"op": "query", "doc": doc, "args": {"mode": mode, **kwargs}})

    def compare(before, doc):
        cases.append({"op": "compare", "before": before, "doc": doc})

    def diagnose(doc, before=None, **args):
        case = {"op": "diagnose", "doc": doc, "args": args}
        if before is not None:
            case["before"] = before
        cases.append(case)

    graph = make_graph(
        ["A", "B", "C", "D", "X", "Ω"],
        [
            ("A", "p", "B", "i"),
            ("A", "p", "B", "i"),
            ("A", "p", "C", "i"),
            ("B", "p", "A", "i"),
            ("D", "p", "D", "i"),
            ("X", "p", "B", "i2"),
            ("C", "p", "X", "i"),
        ],
        external=["X"],
    )
    a, b, _, _, external, unicode_node = graph["nodes"]
    a["ports"][0]["active_targets"] = [ref("B", "i")]
    unicode_node["name"] = "Straße ᾲ ﬃ ꭰ İ ς"
    b["paused"] = True
    b["settings"] = {"overclock": 3}
    a["settings"] = {"processing": False}
    gate = port(a, "i", "input")
    gate.update(
        role="process_input",
        count=4,
        required=6,
        metrics={k: {"state": "observed", "unit": "chips"} for k in ("count", "required")},
    )
    for n, speed, cost in [(a, 256, 200), (b, 128, 100)]:
        n["upgrade"] = dict(
            action="upgrade_component",
            basis="processor_base_clock",
            level=1,
            next_level=2,
            max_level=4,
            cost=cost,
            currency="cash",
            affordable=True,
            unit="Hz",
            current_base_speed=speed,
            next_base_speed=2 * speed,
        )
    del external["ports"]
    p = port(unicode_node, "extra", "bidirectional", resource="mod/chip")
    p["kind"] = "third-party extension"
    p["node_id"] = "third-party extension"
    graph["groups"] = [{"id": "g", "name": "Field", "members": ["A", "B"]}]
    g = store(graph)
    for mode in ("summary", "resources", "boundary", "topology", "components", "search"):
        query(g, mode)
        query(g, mode, max_nodes=1, max_edges=1)
    query(g, "resources", resource="chips")
    query(g, "resources", resource="")
    for text in ("STRASSE", "ᾺΙ", "FFI", "Ꭰ", "i\u0307", "σ", "no match"):
        query(g, "search", text=text)
    query(g, "search", resource="chips", category="field", node_type="process")
    query(g, "nodes", node_ids=["Ω", "A", "Ω", "B"], max_edges=1, max_nodes=2)
    query(g, "nodes", node_ids=["missing"])
    query(g, "nodes", node_ids=[])
    query(g, "summary", max_nodes=1.5)
    query(g, "summary", max_edges=True)
    query(g, "bad")
    query(g, "trace", direction="bad")
    query(g, "path", node_id="A")
    cases.append({"op": "query", "doc": g, "args": {"mode": "summary"}, "stale": True})
    for direction in ("upstream", "downstream"):
        for args in ({}, {"resource": "chips"}, {"max_depth": 0}, {"max_nodes": 1}, {"max_edges": 2}):
            query(g, "trace", node_id="B", direction=direction, **args)
            for target in ("A", "B", "D", "X", "others"):
                query(g, "path", node_id="B", target_id=target, direction=direction, **args)

    diagnose(g)
    for budget in ({"cash": 100}, {"currency": "cash", "amount": 200}, {"cash": -1}, {}, [], {"cash": True}):
        diagnose(g, budget=budget)

    later = copy.deepcopy(graph)
    later.update(tick=16, snapshot_id="later")
    later["nodes"].pop()
    later["nodes"].append(game_node("E"))
    later["nodes"][0]["ports"][0]["active_targets"] = [ref("C", "i")]
    later["nodes"][0]["ports"][1]["count"] = 6.0
    later["nodes"][1]["paused"] = False
    later["nodes"][1]["upgrade"]["affordable"] = False
    later["nodes"][1]["settings"] = {"ratio": None}
    later["connections"].pop(0)
    later["external_node_ids"].append("C")
    later["groups"] = [
        {"id": "g", "name": "Renamed", "members": ["A"]},
        {"id": "g2", "name": "G", "members": ["A"]},
    ]
    g2 = store(later)
    compare(g, g)
    compare(g, g2)
    compare(g2, g)
    diagnose(g2, before=g)
    for field in (
        "desktop_id",
        "session_id",
        "scope",
        "schema_version",
        "phase",
        "game_version",
        "monotonic_ms",
    ):
        incompatible = graph.copy()
        incompatible[field] = 0 if field == "monotonic_ms" else "changed"
        if field == "scope":
            incompatible[field] = {"detail": "compact"}
        other = store(incompatible)
        compare(g, other)
        diagnose(other, before=g)
    implicit = {**graph, "scope": {}}
    explicit = {**graph, "scope": {"detail": "detailed", "include_neighbors": False, "radius": 0}}
    compare(store(implicit), store(explicit))
    reordered = copy.deepcopy(graph)
    reordered["scope"]["categories"] = ["field", "field"]
    compare(g, store(reordered))

    scoped = copy.deepcopy(graph)
    scoped["nodes"] = [a for a in scoped["nodes"] if a["id"] != "X"]
    scoped["external_node_ids"].clear()
    scoped["scope"]["include_neighbors"] = False
    scoped["connections"] = [
        w for w in scoped["connections"] if "X" not in (w["from"]["node_id"], w["to"]["node_id"])
    ]
    scope = store(scoped)
    query(scope, "summary")
    query(scope, "resources", resource="chips")
    query(scope, "boundary")
    query(scope, "path", node_id="B", target_id="X")
    query(scope, "trace", node_id="B", resource="chips")
    compact = copy.deepcopy(scoped)
    del compact["nodes"][0]["ports"]
    compact["nodes"][1]["ports"][0]["resource"] = "mod/unknown"
    compact["nodes"][2]["ports"][0]["direction"] = "unknown"
    compact["nodes"][3]["adapter_state"] = "unsupported"
    compact["nodes"][3]["paused"] = None
    compact["nodes"][4]["ports"][0]["resource"] = None
    subset = store(compact)
    for mode in ("resources", "boundary", "search"):
        query(subset, mode, resource="chips")
    query(subset, "resources")
    query(subset, "trace", node_id="C", resource="chips", direction="downstream")
    diagnose(subset)
    diagnose(subset, before=scope)
    compare(scope, subset)

    def metrics(value, state="observed", unit="chips"):
        sample = make_graph("A")
        p = port(sample["nodes"][0], "p", "input")
        p.update(count=value, required=6, role="process_input")
        p["metrics"] = {
            "count": {"state": state, "unit": unit},
            "required": {"state": "observed", "unit": "chips"},
        }
        if isinstance(value, str):
            p["count"] = None
            p["metrics"]["count"]["exact"] = value
        return store(sample)

    for x, y in (
        (-(1 << 63), (1 << 63) - 1),
        ((1 << 63) - 1, -(1 << 63)),
        (-(1 << 53), 1),
        (0, 0),
        (1, 1.0),
        (2**53 + 1, float(2**53)),
        (-(2**53) - 1, float(-(2**53))),
        (2**53 + 1, 0.5),
        (float(-(2**63)), 2**63 - 1),
        (2**63 - 1, float(2**63)),
    ):
        old = (
            metrics(str(x), "exact_integer") if isinstance(x, int) and abs(x) > (1 << 53) - 1 else metrics(x)
        )
        new = (
            metrics(str(y), "exact_integer") if isinstance(y, int) and abs(y) > (1 << 53) - 1 else metrics(y)
        )
        compare(old, new)
        diagnose(new, before=old)
    compare(metrics(-1e308), metrics(1e308))
    for state in ("unsupported", "non_finite", "unavailable"):
        old, new = metrics(1), metrics(None, state)
        compare(old, new)
        diagnose(new, before=old)
    invalid = metrics(1 << 54)
    compare(metrics(3), invalid)
    diagnose(invalid)
    # A double equal to the rounded integer still falls short of its exact requirement.
    precise = docs[metrics(float(1 << 53))]
    pg = precise["nodes"][0]["ports"][0]
    pg.update(required=None)
    pg["metrics"]["required"] = {"state": "exact_integer", "exact": str((1 << 53) + 1), "unit": "chips"}
    diagnose(len(docs) - 1)

    rng = random.Random(1145)
    for size in (5, 23, 80):
        ids = [f"n{i}" for i in range(size)]
        links = [(rng.choice(ids), f"o{i % 2}", rng.choice(ids), f"i{i}") for i in range(size * 2)]
        sample = make_graph(ids, links, external=ids[1:3])
        ix = store(sample)
        for kwargs in ({}, {"max_nodes": 8, "max_edges": 10}):
            query(ix, "topology", **kwargs)
            query(ix, "trace", node_id=ids[0], **kwargs)
            query(ix, "path", node_id=ids[0], target_id=ids[-1], **kwargs)
    return docs, cases


class NativeAnalysis(unittest.TestCase):
    def test_worker_matches_frozen_reference(self):
        docs, cases = fixtures()
        expected = (ROOT / "tests/fixtures/analysis-v0.3.0.jsonl").read_text(encoding="utf-8").splitlines()
        results = run_cases(docs, cases)
        self.assertEqual((len(docs), len(cases)), (48, 179))
        for case, actual, line in zip(cases, results, expected, strict=True):
            with self.subTest(case=case):
                self.assertEqual(actual, json.loads(line))
