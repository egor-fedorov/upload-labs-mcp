"""Index and query the physical port graph of one immutable capture."""

from collections import Counter, defaultdict, deque
from typing import Any

from .contracts import DomainError

Row = dict[str, Any]
Endpoint = tuple[str, str]
Edge = tuple[Endpoint, Endpoint]


AnalysisError = DomainError


def endpoint(port: Row) -> Endpoint:
    return port["node_id"], port["port_id"]


def port_ref(key: Endpoint) -> Row:
    return {"node_id": key[0], "port_id": key[1]}


def link(edge: Edge) -> Row:
    return {"from": port_ref(edge[0]), "to": port_ref(edge[1])}


def _summary(node: Row) -> Row:
    return {key: node[key] for key in ("id", "name", "type", "category", "paused") if key in node}


class GraphIndex:
    """Index node/port IDs and sorted directed wires once per retained snapshot."""

    def __init__(self, snapshot: Row):
        self.snapshot = snapshot
        self.nodes = {node["id"]: node for node in snapshot["nodes"]}
        self.external = set(snapshot.get("external_node_ids", ()))
        self.members = set(self.nodes) - self.external
        self.ports: dict[Endpoint, Row] = {}
        self.active_targets: dict[Endpoint, set[Endpoint]] = {}
        self.resources: dict[str, set[str]] = defaultdict(set)
        self.detailed_nodes = set()
        for node in self.nodes.values():
            if isinstance(node.get("ports"), list):
                self.detailed_nodes.add(node["id"])
            for port in node.get("ports") or ():
                self.ports[node["id"], port["id"]] = port
                if "active_targets" in port:
                    self.active_targets[node["id"], port["id"]] = {
                        endpoint(t) for t in port["active_targets"]
                    }
                if isinstance(port.get("resource"), str):
                    self.resources[node["id"]].add(port["resource"])

        self.edges = sorted((endpoint(e["from"]), endpoint(e["to"])) for e in snapshot["connections"])
        # A scoped detailed capture also carries references to omitted external nodes.
        # Either representation can supply the same boundary link. Preserve parallel links.
        boundary = Counter(e for e in self.edges if (e[0][0] in self.members) != (e[1][0] in self.members))
        references: Counter[Edge] = Counter()
        for key, port in self.ports.items():
            if key[0] not in self.members:
                continue
            if (source := port.get("source")) and source["node_id"] not in self.members:
                references[endpoint(source), key] += 1
            for target in port.get("targets", ()):
                if target["node_id"] not in self.members:
                    references[key, endpoint(target)] += 1
        self.boundary = sorted((boundary | references).elements())
        scope = snapshot.get("scope", {})
        self.scoped = any(scope.get(k) for k in ("categories", "group_ids", "node_ids"))
        self.boundary_known = (
            not self.scoped or bool(scope.get("include_neighbors")) or self.members <= self.detailed_nodes
        )
        self.outgoing: dict[str, list[Edge]] = defaultdict(list)
        self.incoming: dict[str, list[Edge]] = defaultdict(list)
        self.physical_edges = (
            sorted((Counter(self.edges) | references).elements()) if references else self.edges
        )
        for edge in self.physical_edges:
            self.outgoing[edge[0][0]].append(edge)
            self.incoming[edge[1][0]].append(edge)

    def summary(self) -> Row:
        return {
            "selected_nodes": len(self.members),
            "external_nodes": len(self.external),
            "detailed_nodes": len(self.detailed_nodes & self.members),
            "observed_ports": len(self.ports),
            "connections": len(self.edges),
            "boundary_complete": self.boundary_known,
            "external_suppliers": len({a[0] for a, _ in self.boundary if a[0] not in self.members}),
            "external_consumers": len({b[0] for _, b in self.boundary if b[0] not in self.members}),
        }


def _result(mode: str, records: list[Row], reasons: set[str] | None = None, **metadata: Any) -> Row:
    return {
        "mode": mode,
        "records": records,
        "complete": not reasons,
        "limits_hit": sorted(reasons or ()),
        **metadata,
    }


def _bound(name: str, value: int, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise AnalysisError("bad_request", f"{name} must be an integer from {low} to {high}.")


def _named_endpoint(idx: GraphIndex, key: Endpoint) -> Row:
    return {
        **port_ref(key),
        "node_name": idx.nodes.get(key[0], {}).get("name"),
        "port_name": idx.ports.get(key, {}).get("name"),
    }


def _resource_map(idx: GraphIndex, resource: str | None, node_limit: int, edge_limit: int) -> Row:
    if resource == "":
        raise AnalysisError("bad_request", "Expected a nonempty resource ID.")
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    connections: list[Row] = []
    nodes = set(sorted(idx.members)[:node_limit])
    reasons = {"max_nodes"} if len(nodes) < len(idx.members) else set()
    if not idx.boundary_known:
        reasons.add("boundary_not_captured")
    for node in nodes:
        if node not in idx.detailed_nodes:
            reasons.add("ports_not_captured")
            continue
        for port in idx.nodes[node]["ports"]:
            label = port["resource"]
            if not label:
                reasons.add("unknown_resource")
                continue
            if resource is not None and resource != label:
                continue
            bucket = counts[label]
            bucket["ports"] += 1
            direction = port["direction"]
            bucket["input_ports"] += direction in ("input", "bidirectional")
            bucket["output_ports"] += direction in ("output", "bidirectional")
            if direction not in ("input", "output", "bidirectional", "internal"):
                reasons.add("unknown_port_direction")

    examined_edges = min(edge_limit, len(idx.physical_edges))
    if examined_edges < len(idx.physical_edges):
        reasons.add("max_edges")
    unclassified = 0
    for source, target in idx.physical_edges[:examined_edges]:
        # Scope membership determines the boundary even when a query limit omits a member.
        source_inside, target_inside = source[0] in idx.members, target[0] in idx.members
        if not (source_inside or target_inside):
            continue
        if (source_inside and source[0] not in nodes) or (target_inside and target[0] not in nodes):
            continue
        left = idx.ports.get(source, {}).get("resource")
        right = idx.ports.get(target, {}).get("resource")
        label = left or right
        if not label or (left and right and left != right):
            reasons.add("resource_conflict" if label else "unknown_resource")
            unclassified += 1
            continue
        if resource is not None and resource != label:
            continue
        direction = (
            "internal" if source_inside and target_inside else "outgoing" if source_inside else "incoming"
        )
        counts[label][f"{direction}_connections"] += 1
        if resource is not None:
            active = idx.active_targets.get(source)
            connections.append(
                {
                    "kind": "connection",
                    "resource": label,
                    "direction": direction,
                    "from": _named_endpoint(idx, source),
                    "to": _named_endpoint(idx, target),
                    "resource_basis": "both" if left and right else "source" if left else "target",
                    "transfer_eligible": target in active if active is not None else None,
                }
            )

    fields = (
        "ports",
        "input_ports",
        "output_ports",
        "incoming_connections",
        "internal_connections",
        "outgoing_connections",
    )
    summaries = [
        {"kind": "resource", "resource": label, **{key: bucket[key] for key in fields}}
        for label, bucket in sorted(counts.items())
    ]
    return _result(
        "resources",
        summaries + connections,
        reasons,
        examined_nodes=len(nodes),
        examined_edges=examined_edges,
        unclassified_connections=unclassified,
    )


def _require_node(idx: GraphIndex, node_id: str | None) -> str:
    if not node_id:
        raise AnalysisError("bad_request", "Expected a node ID from this snapshot.")
    if node_id not in idx.nodes:
        raise AnalysisError("node_not_found", f"Node {node_id!r} is outside this snapshot.")
    return node_id


def _walk(
    idx: GraphIndex,
    mode: str,
    start: str,
    destination: str | None,
    direction: str,
    resource: str | None,
    depth_limit: int,
    node_limit: int,
    edge_limit: int,
) -> Row:
    # Each edge is a physical wire. A port resource on a wire is insufficient
    # evidence for a transfer between two different ports *inside* a node.
    reverse = direction == "upstream"
    neighbors = idx.incoming if reverse else idx.outgoing
    queue = deque([(start, 0)])
    parent: dict[str, tuple[str, Edge] | None] = {start: None}
    records: list[Row] = []
    reasons: set[str] = set()
    examined = 0
    while queue and destination not in parent:
        current, depth = queue.popleft()
        options = neighbors.get(current, ())
        if current not in idx.members or (not idx.boundary_known and current not in idx.detailed_nodes):
            reasons.add("selection_boundary")
            records.append({"kind": "frontier", "node_id": current, "reason": "uncaptured_neighbors"})
        if depth == depth_limit:
            if options:
                reasons.add("max_depth")
            continue
        for edge in options:
            if examined >= edge_limit:
                reasons.add("max_edges")
                queue.clear()
                break
            examined += 1
            source, target = edge
            neighbor = source[0] if reverse else target[0]
            if resource is not None:
                labels = {idx.ports.get(p, {}).get("resource") for p in edge} - {None, ""}
                if len(labels) != 1:
                    reasons.add("unknown_resource")
                    records.append({"kind": "frontier", **link(edge), "reason": "unknown_resource"})
                    continue
                if resource not in labels:
                    continue
            if neighbor not in parent and len(parent) >= node_limit:
                reasons.add("max_nodes")
                continue
            observed = {"kind": "connection", **link(edge), "depth": depth + 1}
            port = idx.ports.get(source, {})
            if resource is not None and "active_targets" in port:
                # This means eligible for transfer, not proof of actual throughput.
                active = idx.active_targets.get(source, set())
                observed["transfer_eligible"] = target in active
            records.append(observed)
            if neighbor not in parent:
                parent[neighbor] = current, edge
                onward = neighbors.get(neighbor, ())
                if resource is not None and onward:
                    reasons.add("unverified_internal_route")
                    records.append(
                        {"kind": "frontier", "node_id": neighbor, "reason": "unverified_internal_route"}
                    )
                else:
                    queue.append((neighbor, depth + 1))
            if destination == neighbor:
                break
    if mode == "path":
        if destination not in parent:
            return _result(
                mode,
                [r for r in records if r["kind"] == "frontier"],
                reasons,
                found=None if reasons else False,
                examined_edges=examined,
            )
        path = []
        current = destination
        while step := parent[current]:
            current, edge = step
            path.append({"kind": "connection", **link(edge)})
        path.reverse()
        return _result(mode, path, found=True, examined_edges=examined)
    records.extend(
        {"kind": "node", **_summary(idx.nodes.get(key, {"id": key})), "external": key not in idx.members}
        for key in sorted(parent)
    )
    return _result(mode, records, reasons, visited_nodes=len(parent), examined_edges=examined)


def _components(
    nodes: set[str], adjacent: dict[str, set[str]], reverse: dict[str, set[str]]
) -> list[list[str]]:
    """Kosaraju, iterative so long one-way chains do not use the Python stack."""
    finished = []
    seen = set()
    for start in sorted(nodes):
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(adjacent[start]))]
        while stack:
            current, successors = stack[-1]
            child = next(successors, None)
            if child is None:
                finished.append(current)
                stack.pop()
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(adjacent[child])))
    seen.clear()
    components = []
    for start in reversed(finished):
        if start in seen:
            continue
        seen.add(start)
        group, pending = [], [start]
        while pending:
            current = pending.pop()
            group.append(current)
            for child in reverse[current] - seen:
                seen.add(child)
                pending.append(child)
        components.append(sorted(group))
    return sorted(components)


def _topology(idx: GraphIndex, mode: str, node_limit: int, edge_limit: int) -> Row:
    nodes = set(sorted(idx.members)[:node_limit])
    reasons = {"max_nodes"} if nodes != idx.members else set()
    outgoing, incoming = {n: set() for n in nodes}, {n: set() for n in nodes}
    outgoing_ports: Counter[Endpoint] = Counter()
    examined = 0
    for node in sorted(nodes):
        for edge in idx.outgoing.get(node, ()):
            if examined == edge_limit:
                reasons.add("max_edges")
                break
            examined += 1
            src, dst = edge
            outgoing_ports[src] += 1
            if dst[0] in nodes:
                outgoing[src[0]].add(dst[0])
                incoming[dst[0]].add(src[0])
    records: list[Row] = []
    # The weak components of a partially examined graph can split a real component.
    # Label completed scopes only. Strongly connected sets in a subset still witness cycles.
    if not reasons:
        seen = set()
        for start in sorted(nodes):
            if start in seen:
                continue
            stack = [start]
            seen.add(start)
            while stack:
                node = stack.pop()
                records.append({"kind": "component_member", "component_id": start, "node_id": node})
                for item in sorted((outgoing[node] | incoming[node]) - seen):
                    seen.add(item)
                    stack.append(item)
    for group in _components(nodes, outgoing, incoming):
        if len(group) > 1 or group[0] in outgoing[group[0]]:
            records.extend({"kind": "cycle_member", "component_id": group[0], "node_id": n} for n in group)
    for node in sorted(nodes):
        if len(outgoing[node]) > 1:
            records.append({"kind": "branch", "node_id": node, "observed_consumers": len(outgoing[node])})
        if not reasons and not outgoing[node] and not incoming[node]:
            records.append({"kind": "isolated_in_selection", "node_id": node})
    for port, count in sorted(outgoing_ports.items()):
        if count > 1:
            records.append({"kind": "fanout", **port_ref(port), "observed_wires": count})
    return _result(mode, records, reasons, examined_nodes=len(nodes), examined_edges=examined)


def query_graph_data(
    snapshot: Row,
    mode: str,
    *,
    index: GraphIndex | None = None,
    text: str | None = None,
    node_type: str | None = None,
    category: str | None = None,
    resource: str | None = None,
    node_ids: list[str] | None = None,
    node_id: str | None = None,
    target_id: str | None = None,
    direction: str = "upstream",
    max_depth: int = 3,
    max_nodes: int = 50,
    max_edges: int = 256,
) -> Row:
    """Query an existing snapshot. All paths refer to captured nodes and physical wires."""
    _bound("max_depth", max_depth, 0, 12)
    _bound("max_nodes", max_nodes, 1, 500)
    _bound("max_edges", max_edges, 1, 2000)
    if direction not in ("upstream", "downstream"):
        raise AnalysisError("bad_request", "Expected upstream or downstream.")
    idx = index if index is not None else GraphIndex(snapshot)
    if idx.snapshot is not snapshot:
        raise AnalysisError("stale_snapshot", "The graph index belongs to another snapshot.")
    if mode == "summary":
        return _result(mode, [], **idx.summary())
    if mode == "resources":
        return _resource_map(idx, resource, max_nodes, max_edges)
    if mode == "boundary":
        reasons = set() if idx.boundary_known else {"boundary_not_captured"}
        if len(idx.boundary) > max_edges:
            reasons.add("max_edges")
        records = [
            {"kind": "boundary", "direction": "outgoing" if e[0][0] in idx.members else "incoming", **link(e)}
            for e in idx.boundary[:max_edges]
        ]
        return _result(mode, records, reasons)
    if mode in {"components", "topology"}:
        return _topology(idx, mode, max_nodes, max_edges)
    if mode == "search":
        records = []
        reasons = set()
        for key in sorted(idx.nodes):
            node = idx.nodes[key]
            if text and not any(
                text.casefold() in str(node.get(k, "")).casefold() for k in ("id", "name", "type")
            ):
                continue
            if (node_type and node.get("type") != node_type) or (
                category and node.get("category") != category
            ):
                continue
            if resource:
                if key not in idx.detailed_nodes:
                    reasons.add("ports_not_captured")
                    continue
                if resource not in idx.resources.get(key, ()):
                    continue
            if len(records) == max_nodes:
                reasons.add("max_nodes")
                break
            records.append({"kind": "node", **_summary(node), "external": key in idx.external})
        return _result(mode, records, reasons)

    if mode == "nodes":
        if not node_ids:
            raise AnalysisError("bad_request", "Pass a nonempty list of node_ids.")
        ids = list(dict.fromkeys(node_ids))
        for key in ids:
            _require_node(idx, key)
        reasons = {"max_nodes"} if len(ids) > max_nodes else set()
        records = []
        edges_used = 0
        for key in ids[:max_nodes]:
            node = idx.nodes[key]
            records.append(
                {
                    **{k: v for k, v in node.items() if k != "ports"},
                    "kind": "node",
                    "external": key in idx.external,
                    "ports_captured": key in idx.detailed_nodes,
                }
            )
            for port in node.get("ports") or ():
                # Split fan-out lists into records that the MCP application can page.
                records.append(
                    {
                        **{k: v for k, v in port.items() if k not in ("targets", "active_targets")},
                        "kind": "port",
                        "node_id": key,
                        "active_targets_known": "active_targets" in port,
                    }
                )
                active = {endpoint(t) for t in port.get("active_targets", ())}
                for target in port.get("targets", ()):
                    if edges_used == max_edges:
                        reasons.add("max_edges")
                        break
                    records.append(
                        {
                            "kind": "port_target",
                            "from": {"node_id": key, "port_id": port["id"]},
                            "to": target,
                            "active": endpoint(target) in active if "active_targets" in port else None,
                        }
                    )
                    edges_used += 1
        return _result(mode, records, reasons)

    if mode in {"trace", "path"}:
        start = _require_node(idx, node_id)
        destination = None
        if mode == "path":
            outside = idx.scoped and target_id and target_id not in idx.nodes
            if outside and target_id not in idx.outgoing and target_id not in idx.incoming:
                return _result(
                    mode,
                    [{"kind": "frontier", "node_id": target_id, "reason": "target_outside_capture"}],
                    {"selection_boundary"},
                    found=None,
                    examined_edges=0,
                )
            destination = target_id if outside else _require_node(idx, target_id)
        return _walk(idx, mode, start, destination, direction, resource, max_depth, max_nodes, max_edges)
    raise AnalysisError("bad_request", f"Unknown graph query mode {mode!r}.")
