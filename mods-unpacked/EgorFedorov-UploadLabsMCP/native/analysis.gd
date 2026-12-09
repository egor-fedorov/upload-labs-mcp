extends RefCounted
## Pure entry points shared by the in-game server and standalone replay.
## Callers own validated immutable snapshots and any cached index for their lifetime.

const Index := preload("graph_index.gd")
const Graph := preload("analysis_graph.gd")
const Difference := preload("analysis_difference.gd")
const Diagnostics := preload("analysis_diagnostics.gd")
const Values := preload("analysis_values.gd")
const CaseFold := preload("analysis_casefold.gd")


static func build_index(doc: Dictionary) -> Index:
	return Index.new(doc)


static func query(doc: Dictionary, args: Dictionary, index: Index = null) -> Dictionary:
	return Graph.query(doc, args, index)


static func compatible(before: Dictionary, after: Dictionary) -> Dictionary:
	return Values.compatible(before, after)


static func compare(before: Dictionary, after: Dictionary) -> Dictionary:
	return Difference.compare(before, after)


static func diagnose(doc: Dictionary, args: Dictionary, before: Variant = null) -> Dictionary:
	return Diagnostics.diagnose(doc, args, before)


static func finding_identity(finding: Dictionary) -> Array:
	return Diagnostics.identity(finding)


static func casefold(text: String) -> String:
	return CaseFold.fold(text)
