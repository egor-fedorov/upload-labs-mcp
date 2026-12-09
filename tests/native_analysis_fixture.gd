extends SceneTree
## Runs immutable snapshot operations on a worker, using the same JSON boundary as the server.

const Analysis := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/analysis.gd")
const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")


func _initialize() -> void:
	var worker := Thread.new()
	worker.start(run)
	var result: Dictionary = worker.wait_to_finish()
	var file := FileAccess.open("res://out.json", FileAccess.WRITE)
	file.store_string(JSON.stringify(result, "", true, true))
	quit(1 if result.has("error") else 0)


func run() -> Dictionary:
	var docs := []
	var indices := []
	var source := FileAccess.open("res://docs.jsonl", FileAccess.READ)
	while source.get_position() < source.get_length():
		var parsed := Wire.parse_bytes(source.get_line().to_utf8_buffer())
		if parsed.has("error"):
			return parsed
		docs.append(parsed.result)
		indices.append(Analysis.build_index(parsed.result))
	var cases := Wire.parse_bytes(FileAccess.get_file_as_bytes("res://cases.json"))
	if cases.has("error"):
		return cases
	var results := []
	for case in cases.result:
		var doc: Dictionary = docs[case.doc]
		var before = docs[case.before] if case.has("before") else null
		match case.op:
			"query":
				var index = Analysis.build_index(doc.duplicate()) if case.get("stale") else indices[case.doc]
				results.append(Analysis.query(doc, case.args, index))
			"compare":
				results.append(Analysis.compare(before, doc))
			"diagnose":
				results.append(Analysis.diagnose(doc, case.args, before))
	return {"results": results}
