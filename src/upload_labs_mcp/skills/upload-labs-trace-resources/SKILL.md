---
name: upload-labs-trace-resources
description: Identify the resources wired into, out of, or within an Upload Labs subsystem and trace a supplier or consumer.
---

Resolve a live category or a player-created group with `list_groups()`. Capture its scope once with `snapshot(scope={"categories":["hacking"],"include_neighbors":true})` or use `scope.group_ids`, keeping detailed ports and setting `include_neighbors` to true for external names. If the player supplied an archive, open it and use its snapshot ID throughout.

1. Call `query_graph(mode="resources", snapshot_id=…)` to see which resources occur on the selected ports and connections.
2. Pass the chosen resource ID to the same query to get the matching endpoints. Group the wires by incoming, internal and outgoing direction. Identify suppliers and consumers by node and port. Include disconnected resource ports when they explain a gap.
3. For an upstream or downstream question, use `query_graph(mode="trace", snapshot_id=…, node_id=…, resource=…, direction=…)`. Report where the trace reaches an external boundary or an unverified route within a node.

Continue pages with their cursor. Report coverage limits and conflicting resource labels. A physical wire establishes connectivity. An eligible target can accept a transfer. Measured flow requires observations over time and a verified measurement for that resource.
