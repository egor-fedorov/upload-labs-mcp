extends RefCounted
## Inspects bounded mod manifests for doctor. Never extracts Workshop payloads to disk.

const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const MODS := ["EgorFedorov-UploadLabsMCP", "Egorf-UploadLabsMCP"]
const MANIFEST_LIMIT := 65536
const MAX_CENTRAL := 4 * 1024 * 1024
const MAX_ENTRIES := 16384


static func _mod(bytes: PackedByteArray, path: String, kind: String, issues: Array) -> Dictionary:
	var parsed = Wire.parse_bytes(bytes).get("result")
	if not parsed is Dictionary:
		issues.append("Cannot inspect %s: invalid mod manifest." % path)
		return {}
	var id := "%s-%s" % [parsed.get("namespace"), parsed.get("name")]
	if id not in MODS:
		return {}
	return {"source": kind, "path": path, "id": id, "version": parsed.get("version_number")}


static func _entries(file: FileAccess) -> Dictionary:
	# ZIPReader exposes read_file but no uncompressed length. Inspect the standard
	# central directory before asking it to allocate a manifest.
	var length := file.get_length()
	var tail_size := mini(length, 65535 + 22)
	file.seek(length - tail_size)
	var tail := file.get_buffer(tail_size)
	var end := -1
	for at in range(tail.size() - 22, -1, -1):
		if tail.decode_u32(at) == 0x06054b50 and at + 22 + tail.decode_u16(at + 20) == tail.size():
			end = at
			break
	if end < 0:
		return {"error": "missing ZIP central directory"}
	var count := tail.decode_u16(end + 10)
	var size := tail.decode_u32(end + 12)
	var offset := tail.decode_u32(end + 16)
	if tail.decode_u32(end + 4) != 0 or count != tail.decode_u16(end + 8) or count > MAX_ENTRIES or size > MAX_CENTRAL or offset + size > length - tail_size + end:
		return {"error": "unsupported or oversized ZIP directory"}
	file.seek(offset)
	var catalog := file.get_buffer(size)
	var pos := 0
	var manifest := {}
	for _index in count:
		if pos + 46 > catalog.size() or catalog.decode_u32(pos) != 0x02014b50:
			return {"error": "invalid ZIP entry"}
		var n := catalog.decode_u16(pos + 28)
		var next := pos + 46 + n + catalog.decode_u16(pos + 30) + catalog.decode_u16(pos + 32)
		if next > catalog.size():
			return {"error": "truncated ZIP entry"}
		# Mod Loader manifest paths are ASCII. Unrelated paths may use legacy ZIP encodings.
		var name_ := catalog.slice(pos + 46, pos + 46 + n).get_string_from_ascii()
		for id in MODS:
			if name_ == "mods-unpacked/%s/manifest.json" % id:
				if manifest.has(name_) or catalog.decode_u32(pos + 24) > MANIFEST_LIMIT or catalog.decode_u16(pos + 8) & 1:
					return {"error": "duplicate, encrypted or oversized mod manifest"}
				manifest[name_] = catalog.decode_u32(pos + 24)
		pos = next
	if pos != catalog.size():
		return {"error": "unexpected trailing ZIP directory data"}
	return {"found": manifest}


static func _read_zip(path: String, kind: String, issues: Array) -> Array:
	var out := []
	if FileAccess.get_size(path) < 22:
		issues.append("Cannot inspect %s: empty ZIP." % path)
		return out
	var input := FileAccess.open(path, FileAccess.READ)
	if input == null:
		issues.append("Cannot open %s." % path)
		return out
	var catalog := _entries(input)
	if catalog.has("error"):
		issues.append("Cannot inspect %s: %s." % [path, catalog.error])
		return out
	if catalog.found.is_empty():
		return out
	var zip := ZIPReader.new()
	if zip.open(path) != OK:
		issues.append("Cannot read mod archive %s." % path)
		return out
	for name_ in catalog.found:
		var contents := zip.read_file(name_)
		if contents.size() != catalog.found[name_]:
			issues.append("Incomplete mod manifest in %s." % path)
			continue
		var mod := _mod(contents, path, kind, issues)
		if not mod.is_empty():
			out.append(mod)
	zip.close()
	return out


static func _folder(path: String, kind: String, issues: Array) -> Array:
	var dir := DirAccess.open(path)
	var mods := []
	if dir:
		for name_ in dir.get_files():
			if name_.get_extension().to_lower() == "zip":
				mods.append_array(_read_zip(path.path_join(name_), kind, issues))
	return mods


static func inspect_install(apps: String, game: String, issues: Array) -> Array:
	var mods := _folder(game.path_join("mods"), "manual", issues)
	var workshop := apps.path_join("workshop/content/3606890")
	var dir := DirAccess.open(workshop)
	if dir:
		for item in dir.get_directories():
			mods.append_array(_folder(workshop.path_join(item), "workshop", issues))
	for id in MODS:
		var path := game.path_join("mods-unpacked/%s/manifest.json" % id)
		if not FileAccess.file_exists(path):
			continue
		var bytes := FileAccess.get_size(path)
		if bytes <= 0 or bytes > MANIFEST_LIMIT:
			issues.append("Cannot inspect %s: expected a manifest of up to 64 KiB." % path)
			continue
		var file := FileAccess.open(path, FileAccess.READ)
		if file:
			var mod := _mod(file.get_buffer(bytes), path, "unpacked", issues)
			if not mod.is_empty():
				mods.append(mod)
	if mods.size() > 1:
		issues.append("Multiple copies of Upload Labs MCP detected for %s. Select a single copy." % game)
	for mod in mods:
		if mod.id == MODS[1]:
			issues.append("Old Egorf namespace detected. Back up the old ZIP outside mods before upgrading.")
			break
	return mods
