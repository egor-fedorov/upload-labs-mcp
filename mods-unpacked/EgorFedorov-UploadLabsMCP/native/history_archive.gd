extends RefCounted
## Worker-only operations. Native writers share one commit lock and primary root.
## Old Python archive directories are read-only sources, in caller-supplied order.

const Model := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/history_model.gd")
const Wire := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/json_wire.gd")
const Fold := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/analysis_casefold.gd")
const ARCHIVE_LIMIT := 128 * 1024 * 1024
const MAX_MATCHES := 4096
const LOCK := ".native-write-lock"

var roots := []
var write_root := ""
var quota := ARCHIVE_LIMIT
var id_pattern := RegEx.create_from_string(r"\A[0-9a-f]{32}\z")
var name_pattern := RegEx.create_from_string(r"\A(?: |[^\p{C}\p{Z}]){1,128}\z")


func _init(primary: String, legacy: Array = []) -> void:
	for path in [primary] + legacy:
		if path is String and not path.is_empty():
			var absolute := ProjectSettings.globalize_path(path).simplify_path()
			if path == primary:
				write_root = absolute
			if absolute not in roots:
				roots.append(absolute)


func valid_name(label: Variant) -> bool:
	return label == null or (label is String and not label.strip_edges().is_empty() and name_pattern.search(label) != null)


static func _io(hint: String) -> Dictionary:
	return Model.failure("archive_io", "archive", hint)


static func _cancelled() -> Dictionary:
	return Model.failure("cancelled", "archive", "Archive operation cancelled.")


static func _directory(path: String, create: bool) -> Dictionary:
	var parent := DirAccess.open(path.get_base_dir())
	if parent != null and (parent.is_link(path.get_file()) or parent.file_exists(path.get_file())):
		return _io("The snapshot directory must be a directory without a symbolic link or reparse point.")
	if not DirAccess.dir_exists_absolute(path):
		if not create:
			return {"result": null}
		if DirAccess.make_dir_recursive_absolute(path) != OK and not DirAccess.dir_exists_absolute(path):
			return _io("The native snapshot directory could not be created.")
		if OS.get_name() != "Windows":
			FileAccess.set_unix_permissions(path, 448)
	var dir := DirAccess.open(path)
	if dir == null:
		return _io("The snapshot directory could not be opened.")
	return {"result": dir}


static func _read(dir: DirAccess, file: String, limit: int) -> Dictionary:
	# The stat-based length check also keeps zero-length special files (FIFOs)
	# out of FileAccess.open, which otherwise may block a worker indefinitely.
	var path := dir.get_current_dir().path_join(file)
	if dir.is_link(file) or not dir.file_exists(file):
		return {}
	var length := FileAccess.get_size(path)
	if length <= 0 or length > limit:
		return {}
	var input := FileAccess.open(path, FileAccess.READ)
	if input == null or input.get_length() != length or dir.is_link(file):
		return {}
	var data := input.get_buffer(length)
	if data.size() != length or input.get_length() != length:
		return {}
	return Wire.parse_bytes(data)


func _metadata(dir: DirAccess, id: String) -> Dictionary:
	var file := id + ".meta"
	if not dir.is_link(file) and not dir.file_exists(file) and not dir.dir_exists(file):
		return {"name": null, "captured_at": null, "valid": true}
	var values = _read(dir, file, 2048).get("result")
	if values is Dictionary and values.has("name") and valid_name(values.name) and Model.timestamp(values.get("captured_at")) != null:
		return {"name": values.name.strip_edges() if values.name is String else null, "captured_at": values.captured_at, "valid": true}
	return {"name": null, "captured_at": null, "valid": false}


func open_archive(id: Variant, schema: Dictionary) -> Dictionary:
	if not id is String or id_pattern.search(id) == null:
		return Model.failure("archive_invalid", "archive", "Expected an archive ID returned by save or list_archives.")
	for path in roots:
		var directory := _directory(path, false)
		if directory.has("error"):
			return directory
		var dir: DirAccess = directory.result
		if dir == null:
			continue
		var file: String = id + ".json"
		if not dir.file_exists(file) and not dir.is_link(file) and not dir.dir_exists(file):
			continue
		var data := _read(dir, file, Model.MAX_SNAPSHOT)
		var checked := Model.validated(data.get("result"), schema, true)
		if checked.has("error"):
			return checked
		checked.result.name = _metadata(dir, id).name
		return checked
	return Model.failure("archive_not_found", "archive", "This archive does not exist in the configured snapshot directories.")


func _usage(dir: DirAccess, cancel: Callable) -> Dictionary:
	var size := 0
	if dir.list_dir_begin() != OK:
		return _io("Could not check the snapshot archive quota.")
	var entry := dir.get_next()
	while not entry.is_empty():
		if cancel.call():
			return _cancelled()
		var ext := entry.get_extension()
		var stem := entry.get_basename()
		if not dir.current_is_dir() and not dir.is_link(entry):
			if id_pattern.search(stem) != null and (ext == "tmp" or (ext == "meta" and not dir.file_exists(stem + ".json"))):
				if dir.remove(entry) != OK:
					return _io("Could not clean an unfinished archive.")
			elif ext == "meta" or ext == "json":
				var bytes := FileAccess.get_size(dir.get_current_dir().path_join(entry))
				if bytes < 0:
					return _io("Could not measure an existing archive.")
				size += bytes
		entry = dir.get_next()
	return {"result": size}


static func _write(path: String, data: PackedByteArray) -> bool:
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		return false
	if OS.get_name() != "Windows":
		FileAccess.set_unix_permissions(path, 384)
	var stored := file.store_buffer(data)
	file.flush()
	return stored and file.get_error() == OK and file.get_length() == data.size()


func _commit(dir: DirAccess, doc: Dictionary, name: Variant, cancel: Callable) -> Dictionary:
	var usage := _usage(dir, cancel)
	if usage.has("error"):
		return usage
	var bytes := JSON.stringify(doc, "", false, true).to_utf8_buffer()
	var meta := JSON.stringify({"name": name, "captured_at": doc.captured_at}, "", false).to_utf8_buffer()
	if int(usage.result) + bytes.size() + meta.size() > quota:
		return Model.failure("archive_full", "archive", "Remove an exported snapshot to free archive space.")
	if cancel.call():
		return _cancelled()
	var id := Crypto.new().generate_random_bytes(16).hex_encode()
	var path := dir.get_current_dir().path_join(id)
	for ext in [".json", ".tmp", ".meta"]:
		if dir.file_exists(id + ext) or dir.dir_exists(id + ext) or dir.is_link(id + ext):
			return _io("Archive ID collision. Retry the save.")
	var staged := _write(path + ".tmp", bytes) and _write(path + ".meta", meta)
	if staged and not cancel.call() and dir.rename(id + ".tmp", id + ".json") == OK:
		return {"result": {"archive_id": id, "name": name}}
	for ext in [".tmp", ".meta"]:
		if dir.file_exists(id + ext):
			dir.remove(id + ext)
	return _cancelled() if cancel.call() else _io("Could not commit the snapshot archive.")


# Local doctor only. Never return paths through the public MCP error contract.
static func lock_issue(root: String) -> String:
	if root.is_empty():
		return ""
	var opened := _directory(root, false)
	var dir: DirAccess = opened.get("result")
	if dir == null:
		return opened.get("error", {}).get("hint", "")
	var path := root.path_join(LOCK)
	if dir.is_link(LOCK) or dir.file_exists(LOCK):
		return "Unexpected archive lock file or link at %s. Inspect it locally before retrying." % path
	if not dir.dir_exists(LOCK):
		return ""
	var modified := FileAccess.get_modified_time(path)
	var age := " (age %ds)" % maxi(0, int(Time.get_unix_time_from_system()) - modified) if modified > 0 else ""
	return "Archive lock at %s%s. Retry when saving finishes. After a crash, close the game and all clients, then remove this directory only if empty." % [path, age]


func _lock(dir: DirAccess, cancel: Callable, create: Callable) -> Dictionary:
	var until := Time.get_ticks_msec() + 2000
	while true:
		if cancel.call():
			return _cancelled()
		if dir.is_link(LOCK) or dir.file_exists(LOCK) or dir.is_link(".lock"):
			return _io("The archive write lock has an unexpected file type.")
		if create.call(LOCK) == OK:
			return {}
		# The winner can remove the directory between make_dir and dir_exists.
		# Retry the atomic acquisition. Never infer ownership from a missing path.
		if Time.get_ticks_msec() >= until:
			if not dir.dir_exists(LOCK) or dir.is_link(LOCK):
				return _io("Could not create the archive write lock.")
			return Model.failure("archive_busy", "archive", "Retry after the other writer finishes. After a crash, close all native writers and remove the empty .native-write-lock directory.")
		OS.delay_msec(10)
	return _io("Could not acquire the archive write lock.")


func save(doc: Dictionary, label: Variant, cancel: Callable) -> Dictionary:
	if not valid_name(label):
		return Model.failure("bad_request", "input", "Use a printable archive name of 1 to 128 characters.")
	if write_root.is_empty():
		return _io("Configure a primary archive directory.")
	var directory := _directory(write_root, true)
	if directory.has("error"):
		return directory
	var dir: DirAccess = directory.result
	var locked := _lock(dir, cancel, dir.make_dir)
	if locked.has("error"):
		return locked
	var result := _commit(dir, doc, label.strip_edges() if label is String else null, cancel)
	dir.remove(LOCK)
	return result


static func _newer(a: Dictionary, b: Dictionary) -> bool:
	return a.time > b.time if a.time != b.time else a.archive_id > b.archive_id


func list_archives(query: Variant, cancel: Callable) -> Dictionary:
	var search := Fold.fold(query if query is String else "")
	var newest := []
	var matched := 0
	var unreadable := 0
	var previous_dirs := []
	for path in roots:
		var directory := _directory(path, false)
		if directory.has("error"):
			return directory
		var dir: DirAccess = directory.result
		if dir == null:
			continue
		if dir.list_dir_begin() != OK:
			return _io("Could not enumerate the snapshot directory.")
		var file := dir.get_next()
		while not file.is_empty():
			if cancel.call():
				return _cancelled()
			var id := file.get_basename()
			var eligible := file.ends_with(".json") and id_pattern.search(id) != null and not dir.is_link(file) and not dir.current_is_dir()
			if eligible:
				for previous in previous_dirs:
					if previous.file_exists(file) or previous.dir_exists(file) or previous.is_link(file):
						eligible = false
						break
			if eligible:
				var meta := _metadata(dir, id)
				if not meta.valid:
					unreadable += 1
				if search.is_empty() or (meta.name is String and Fold.fold(meta.name).contains(search)):
					matched += 1
					var modified := FileAccess.get_modified_time(path.path_join(file))
					newest.append({"archive_id": id, "name": meta.name, "captured_at": meta.captured_at, "time": modified})
					if newest.size() >= 2 * MAX_MATCHES:
						newest.sort_custom(_newer)
						newest.resize(MAX_MATCHES)
			file = dir.get_next()
		previous_dirs.append(dir)
	newest.sort_custom(_newer)
	if newest.size() > MAX_MATCHES:
		newest.resize(MAX_MATCHES)
	for row in newest:
		row.saved_at = Time.get_datetime_string_from_unix_time(row.time) + "Z"
		row.erase("time")
	var limits := []
	if matched > newest.size():
		limits.append("max_archives")
	if unreadable > 0:
		limits.append("unreadable_metadata")
	return {"result": {"records": newest, "matched": matched, "unreadable_metadata": unreadable, "complete": limits.is_empty(), "limits_hit": limits}}
