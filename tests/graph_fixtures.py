"""Synthetic game and archive inputs for the native tests."""

import copy


def document(tick=1):
    return {
        "schema_version": 1,
        "session_id": "g",
        "desktop_id": "a",
        "tick": tick,
        "monotonic_ms": tick * 50,
        "game_version": "3.0.16",
        "captured_at": "2026-12-01T10:00:00Z",
        "phase": "post_tick",
        "scope": {},
        "nodes": [],
        "connections": [],
        "external_node_ids": [],
        "groups": [],
    }


def detailed(port_value, metadata):
    unavailable = {"state": "unavailable", "unit": None}
    port = {
        "id": "p",
        "name": "",
        "direction": "internal",
        "resource": None,
        "source": None,
        "targets": [],
        "count": port_value,
        "production": None,
        "required": None,
        "metrics": {"count": metadata, "production": unavailable, "required": unavailable},
    }
    return {**document(), "nodes": [{"id": "n", "name": "", "type": "another_mod", "ports": [port]}]}


def wired():
    data = detailed(None, {"state": "unavailable", "unit": None})
    source = data["nodes"][0]
    target = copy.deepcopy(source)
    target["id"] = "b"
    data["nodes"].append(target)
    for node, direction in ((source, "output"), (target, "input")):
        node["ports"][0]["direction"] = direction
        other = copy.deepcopy(node["ports"][0])
        other["id"] = "q"
        node["ports"].append(other)
    for a, b in zip(source["ports"], target["ports"], strict=True):
        src = {"node_id": source["id"], "port_id": a["id"]}
        dst = {"node_id": target["id"], "port_id": b["id"]}
        a["targets"].append(dst)
        b["source"] = src
        data["connections"].append({"from": src, "to": dst})
    return data


def broken_wires():
    for mutation in range(6):
        graph = wired()
        a, b = graph["nodes"]
        match mutation:
            case 0:
                graph["connections"].pop()
            case 1:
                b["ports"][0]["source"] = None
            case 2:
                b["ports"][0]["id"] = "renamed"
            case 3:
                a["ports"][0]["targets"].clear()
            case 4:
                graph["connections"].append(graph["connections"][0])
            case 5:
                a["ports"][0]["direction"] = "input"
        yield graph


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
