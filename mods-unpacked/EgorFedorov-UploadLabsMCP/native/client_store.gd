extends RefCounted
## Maintenance is local to the running export. Neither CLI paths nor MCP arguments
## select a directory for deletion. Prepare and prune serialize generation changes.

const Activation := preload("res://mods-unpacked/EgorFedorov-UploadLabsMCP/native/activation.gd")
const LOCK := ".native-client-lock"
const MAX_PACK := 16 * 1024 * 1024
const MARKER := r"\Ag-[0-9]{16}-[0-9a-f]{32}\z"


static func acquire(dir: DirAccess) -> String:
	if dir.is_link(LOCK) or dir.make_dir(LOCK) != OK:
		return "Client maintenance unavailable. Close the game and all clients. After a crash, check the empty lock directory at " + dir.get_current_dir().path_join(LOCK)
	return ""


static func release(dir: DirAccess) -> String:
	if dir.is_link(LOCK) or dir.remove(LOCK) != OK:
		return "Could not release the client maintenance lock at " + dir.get_current_dir().path_join(LOCK)
	return ""


static func _installed() -> DirAccess:
	var executable := OS.get_executable_path()
	var windows := OS.get_name() == "Windows"
	var runtime := "windows-x86_64-v1" if windows else "linux-x86_64-v1"
	var binary := "analyzer.exe" if windows else "analyzer"
	var base := executable.get_base_dir().get_base_dir().get_base_dir().get_base_dir()
	var dir := DirAccess.open(base)
	if dir == null or executable.get_file() != binary:
		return null
	for name in ["upload-labs-mcp", "clients", runtime]:
		if dir.is_link(name) or dir.change_dir(name) != OK:
			return null
	if not dir.is_equivalent(dir.get_current_dir(), executable.get_base_dir()):
		return null
	for file in [binary, "analyzer.pck"]:
		if dir.is_link(file) or not dir.file_exists(file):
			return null
	if dir.is_link("programs") or not dir.dir_exists("programs"):
		return null
	return dir


static func prune() -> Dictionary:
	var report := {"markers_removed": 0, "packs_removed": 0, "bytes_removed": 0, "retained": 0, "skipped": 0, "error": ""}
	var dir := _installed()
	if dir == null:
		report.error = "Run the doctor command copied from Preferences for a prepared, unredirected client."
		return report
	report.error = acquire(dir)
	if report.error.is_empty():
		report.error = _prune_locked(dir, report)
		var problem := release(dir)
		if not problem.is_empty():
			report.error = problem
	return report


static func _verified(programs: DirAccess, digest: String) -> bool:
	var name := digest + ".pck"
	if digest.is_empty() or programs.is_link(name) or not programs.file_exists(name):
		return false
	var path := programs.get_current_dir().path_join(name)
	var size := FileAccess.get_size(path)
	return size > 0 and size <= MAX_PACK and FileAccess.get_sha256(path) == digest


static func _prune_locked(dir: DirAccess, report: Dictionary) -> String:
	var programs := DirAccess.open(dir.get_current_dir().path_join("programs"))
	if programs == null or dir.is_link("programs"):
		return "The program directory is unavailable or redirected."
	var pattern := RegEx.create_from_string(MARKER)
	var markers := []
	dir.include_hidden = true
	if dir.list_dir_begin() != OK:
		return "Cannot enumerate client generations."
	var name := dir.get_next()
	while not name.is_empty():
		if name.begins_with("g-"):
			if dir.is_link(name) or dir.current_is_dir() or pattern.search(name) == null:
				return "Unexpected generation marker. Inspect the installation before pruning."
			markers.append(name)
		elif name.begins_with(".prepare-"):
			return "Client preparation may be in progress."
		name = dir.get_next()
	dir.list_dir_end()
	markers.sort()
	markers.reverse()
	if markers.is_empty() or Activation.latest(dir) != markers[0]:
		return "Cannot establish the active client generation."
	var seen := {}
	var obsolete := {}
	var previous := ""
	# Verify every marker and pack before the first deletion. Keep the two newest
	# distinct programs even when a rollback reactivates an older digest.
	for marker: String in markers:
		var generation := marker.substr(2, 16)
		var digest := Activation.digest(dir, marker)
		if generation == previous or (not seen.has(digest) and not _verified(programs, digest)):
			return "Ambiguous generation or damaged program. Check the client files before pruning."
		previous = generation
		if seen.has(digest) or seen.size() >= 2:
			obsolete[marker] = digest
		seen[digest] = true
	var keep := seen.keys().slice(0, 2)
	report.retained = keep.size()
	for file in programs.get_files():
		if file.begins_with(".prepare-"):
			return "Client preparation may be in progress."
		if not file.ends_with(".pck") or not seen.has(file.trim_suffix(".pck")):
			report.skipped += 1
	# Remove obsolete references first. An interruption can only leave an
	# unreferenced pack, which a later run treats as an unmanaged file.
	for marker in obsolete:
		if Activation.latest(dir) != markers[0] or Activation.digest(dir, marker) != obsolete[marker]:
			return "The active generation or a marker changed during cleanup."
		if dir.remove(marker) != OK:
			return "Could not remove a superseded client marker."
		report.markers_removed += 1
		report.bytes_removed += 64
	for digest in seen:
		if digest in keep:
			continue
		if Activation.latest(dir) != markers[0] or dir.is_link("programs") or not _verified(programs, digest):
			return "The client changed during cleanup."
		var file: String = digest + ".pck"
		var size := FileAccess.get_size(programs.get_current_dir().path_join(file))
		if programs.remove(file) != OK:
			return "Could not remove a superseded client pack."
		report.packs_removed += 1
		report.bytes_removed += size
	return ""
