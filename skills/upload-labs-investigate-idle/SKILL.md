---
name: upload-labs-investigate-idle
description: Investigate an idle Upload Labs node and distinguish a sampled pause or input shortage from recurring idle time.
---

Resolve the node ID on the player's current desktop. Capture `scope={"node_ids":[id],"radius":1,"include_neighbors":true}`. Use `diagnose(snapshot_id=…)` to find evidence for a pause or an unmet stock recipe input. Quote the observed amount, requirement and unit from the affected port. An unconnected input can be optional.

For a question about persistence, start `observe(action="start", scope=…, interval_seconds=2, duration_seconds=60, max_samples=30)`, adjusting the window to the player's question. Keep the watch ID in the same MCP session. Read it with `observe(action="read", watch_id=…)` and retrieve the findings with `diagnose(watch_id=…)`. Stop the watch if the player ends the investigation early.

Report the observation interval, successful samples, missed samples and counts of observed idle, running and paused states. Check `complete`, `limits_hit` and the first and last sample times. Counts describe sampled states only. Never extrapolate an idle time fraction across gaps. Explain any unobserved intervals and identify a check the player can perform on the suspected node.
