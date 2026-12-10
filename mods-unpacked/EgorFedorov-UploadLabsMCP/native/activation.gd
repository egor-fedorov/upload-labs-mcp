extends RefCounted
## A new, uniquely named generation record is the atomic commit for a client
## preparation. Existing processes retain the already loaded program pack.

static func latest(directory: DirAccess) -> String:
	var last := ""
	directory.list_dir_begin()
	var file := directory.get_next()
	while not file.is_empty():
		if file.length() == 51 and file.begins_with("g-") and file[18] == "-" and file.substr(2, 16).is_valid_int() and file.substr(19).is_valid_hex_number(false) and file > last:
			last = file
		file = directory.get_next()
	directory.list_dir_end()
	return last

static func digest(directory: DirAccess, marker: String) -> String:
	if marker.is_empty() or directory.is_link(marker):
		return ""
	var path := directory.get_current_dir().path_join(marker)
	if FileAccess.get_size(path) != 64:
		return ""
	var value := FileAccess.get_file_as_string(path)
	return value if value.length() == 64 and value == value.to_lower() and value.is_valid_hex_number(false) else ""
