extends "res://desktop.gd"
## Run through benchmark_pages.py, which sets up a disposable packaged project.

func _initialize() -> void:
	super()
	run_benchmark.call_deferred()


func sample(request: Dictionary) -> Dictionary:
	request["protocol"] = "upload-labs/1"
	var reply := bridge._dispatch(JSON.stringify(request))
	assert(reply.has("result"), str(reply))
	reply["protocol"] = "upload-labs/1"
	var wire := (JSON.stringify(reply, "", false, true) + "\n").to_utf8_buffer()
	return {"cursor": reply.result.get("next_cursor"), "bytes": wire.size()}


func p95(samples: Array) -> float:
	samples.sort()
	return samples[ceili(samples.size() * 0.95) - 1] / 1000.0


func run_benchmark() -> void:
	for count in [200, 1000]:
		make_desktop()
		make_ring(count)
		var full := {"method": "get_detailed_graph", "categories": ["uncategorized"]}
		var full_samples := []
		var wire_bytes := 0
		for run in range(23):
			await process_frame
			var start := Time.get_ticks_usec()
			wire_bytes = sample(full).bytes
			if run >= 3:
				full_samples.append(Time.get_ticks_usec() - start)
		print("Full snapshot: %d nodes, %d bytes, p95 %.2f ms" % [count, wire_bytes, p95(full_samples)])

		for readers in [1, 2]:
			var initial := {"method": "get_graph_page", "categories": ["uncategorized"], "include_ports": true}
			var first := []
			var rest := []
			for run in range(23):
				bridge.pager.clear()
				await process_frame
				var cursors := []
				var start := Time.get_ticks_usec()
				for i in range(readers):
					cursors.append(sample(initial).cursor)
				if run >= 3:
					first.append(Time.get_ticks_usec() - start)
				# Three complete traversals supply hundreds of continuation samples.
				if run >= 20:
					while cursors.any(func(c): return c != null):
						await process_frame
						start = Time.get_ticks_usec()
						for i in range(readers):
							if cursors[i] != null:
								cursors[i] = sample({"method": "get_graph_page", "cursor": cursors[i]}).cursor
						rest.append(Time.get_ticks_usec() - start)
			print("Paged: %d nodes, %d reader(s), active frame p95 first %.2f ms, continuation %.2f ms" %
					[count, readers, p95(first), p95(rest)])
		globals.desktop.free()
	quit()
