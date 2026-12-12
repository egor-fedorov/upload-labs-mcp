"""Read-only game analysis, explicit local archives and bounded MCP results."""

import asyncio
from collections.abc import Awaitable, Callable
from threading import Event
from typing import Annotated, Literal

from mcp import types
from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from pydantic import Field, ValidationError

from . import analysis
from .contracts import (
    ArchivePage,
    DiagnosisPage,
    DifferencePage,
    DomainError,
    IdList,
    ObservationInfo,
    Outcome,
    QueryMode,
    QueryPage,
    Reference,
    Scope,
)
from .history import MAX_ARCHIVE_NAME, PAGE_LIMIT, History, compact, memory_size, wire_size
from .observation import Observations
from .settings import BridgeError

READ = types.ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
LOCAL = types.ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
Budget = Literal["normal", "extended"]


def selector_error(tool, args):
    if tool in {"get_graph", "get_graph_page"}:
        if args.get("category") is not None or args.get("scope") is not None:
            return 'Use categories=["hacking"] or group_ids on a live graph read.'
    if tool in {"snapshot", "query_graph", "diagnose", "observe"}:
        if (
            args.get("categories") is not None
            or args.get("group_ids") is not None
            or tool != "query_graph"
            and args.get("category") is not None
        ):
            return 'Put filters in scope, for example scope={"categories":["hacking"]}.'
    if tool == "query_graph":
        mode = args.get("mode", "summary")
        if args.get("category") is not None and mode != "search":
            return 'Use scope={"categories":["hacking"]} for a subsystem. category filters mode=search only.'
        for key, modes in {
            "text": ["search"],
            "node_type": ["search"],
            "node_id": ["trace", "path"],
            "target_id": ["path"],
            "node_ids": ["nodes"],
            "resource": ["resources", "search", "trace", "path"],
        }.items():
            if args.get(key) is not None and mode not in modes:
                return f"{key} requires mode {' or '.join(modes)}."
    return None


class UploadLabsServer(MCPServer):
    """Validate continuation arguments before SDK defaults can hide explicit fields."""

    def __init__(self, *args, history: History, **kwargs):
        super().__init__(*args, **kwargs)
        self.history = history

    async def call_tool(self, name, arguments, context=None):
        if hint := selector_error(name, arguments):
            return _failure(DomainError("bad_request", hint, "input"))
        paged = {"query_graph", "compare_snapshots", "diagnose", "observe", "list_archives"}
        if name in paged and arguments.get("cursor") is not None:
            allowed = {"cursor", "action"} if name == "observe" else {"cursor"}
            if (
                not arguments["cursor"]
                or arguments.keys() != allowed
                or (name == "observe" and arguments.get("action") != "read")
            ):
                hint = (
                    "Continue with a nonempty cursor and action=read."
                    if name == "observe"
                    else "Continue with a nonempty cursor alone."
                )
                return _failure(DomainError("bad_request", hint, "input"))
        if name == "observe" and "capture_budget" in arguments:
            return _failure(DomainError("bad_request", "Observations always use the normal budget.", "input"))
        with self.history.pending_handles() as commit_handles:
            result = await super().call_tool(name, arguments, context)
            if isinstance(result, types.CallToolResult) and not result.is_error:
                commit_handles()
            return result


class WatchPage(ObservationInfo):
    next_cursor: str | None = None
    records: list[dict] = []


class Analytics:
    def __init__(self, request: Callable[..., Awaitable[dict]], *, history=None):
        self.request = request
        self.history = history or History()
        self.watches = Observations(self.history, self.capture_doc, analysis.diagnose_data)

    async def close(self):
        await self.watches.close()
        self.history.entries.clear()

    async def capture_doc(self, scope, budget):
        return await self.request("capture_snapshot", **scope, budget=budget)

    async def resolve(self, snapshot_id, scope, budget=None):
        if snapshot_id is not None:
            if scope is not None or budget is not None:
                raise DomainError(
                    "bad_request", "Select a retained snapshot or request a fresh scope.", "input"
                )
            ref = self.history.reference(snapshot_id)
        else:
            doc = await self.capture_doc((scope or Scope()).wire(), budget or "normal")
            ref = self.history.capture(doc, "live_capture")
        doc, _ = self.history.get(ref["snapshot_id"], "snapshot")
        return ref, doc

    def indexed(self, ref, doc):
        entry = self.history.entries[ref["snapshot_id"]]
        index = entry.index
        if index is None:
            index = analysis.GraphIndex(doc)
            # Charge even shared objects conservatively; the request still works
            # with a transient index when retaining it would exceed the quota.
            size = memory_size(index)
            if sum(item.size for item in self.history.entries.values()) + size <= self.history.limit:
                entry.index = index
                entry.size += size
        return index

    async def compare(self, before, after, capture_budget=None):
        left, _ = self.history.get(before, "snapshot")
        if after is None:
            scope = {k: v for k, v in left["scope"].items() if k in Scope.model_fields}
            right = await self.capture_doc(Scope.model_validate(scope).wire(), capture_budget or "normal")
        else:
            if capture_budget is not None:
                raise DomainError("bad_request", "A capture budget applies only to a new snapshot.", "input")
            right, _ = self.history.get(after, "snapshot")
        changes = analysis.compare_data(left, right)
        if after is None:
            after = self.history.capture(right, "live_capture")["snapshot_id"]
        return self.history.page(
            {**changes, "before_id": before, "after_id": after}, tool="compare_snapshots"
        )


def _failure(exc: Exception) -> types.CallToolResult:
    code = getattr(exc, "reason", None) or getattr(exc, "code", None)
    code = code or ("archive_io" if isinstance(exc, OSError) else "config_invalid")
    value = {
        "error": {
            "code": code,
            "stage": getattr(exc, "stage", "connection" if isinstance(exc, BridgeError) else "analysis"),
            "retryable": code in {"timeout", "scene_loading", "not_listening", "capture_busy"},
            "hint": str(exc)[:700],
        }
    }
    return types.CallToolResult(
        is_error=True, content=[types.TextContent(type="text", text=compact(value))], structured_content=value
    )


async def outcome(operation, model):
    try:
        data = await operation
        if wire_size(data) > PAGE_LIMIT:
            raise DomainError("record_too_large", "Narrow the selection or reduce the detail.", "output")
        try:
            model.model_validate(data)
        except ValidationError as exc:
            raise DomainError(
                "invalid_result", "The analysis produced an invalid response.", "output"
            ) from exc
        value = {"data": data}
    except (DomainError, analysis.AnalysisError, BridgeError, OSError) as exc:
        return _failure(exc)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=compact(value))],
        structured_content=value,
    )


def register(mcp: MCPServer, api: Analytics):
    @mcp.tool(annotations=LOCAL)
    async def snapshot(
        ctx: Context,
        action: Literal["capture", "save", "open", "release"] = "capture",
        scope: Scope | None = None,
        snapshot_id: str | None = None,
        archive_id: str | None = None,
        budget: Budget = "normal",
        name: Annotated[str, Field(min_length=1, max_length=MAX_ARCHIVE_NAME)] | None = None,
    ) -> Annotated[types.CallToolResult, Outcome[Reference]]:
        """Capture a post-tick scope once. Retain the returned ID for analysis or comparison.
        Use extended only for an explicitly requested, potentially slower manual capture.
        Save a snapshot ID with an optional searchable name. Open its archive ID while the game is offline.
        """

        async def run():
            if name is not None and action != "save":
                raise DomainError("bad_request", "An archive name applies only to save.", "input")
            if action == "capture" and snapshot_id is None and archive_id is None:
                await ctx.report_progress(0, 1, "Waiting for a completed simulation tick")
                ref, _ = await api.resolve(None, scope, budget)
                await ctx.report_progress(1, 1, "Snapshot captured")
                return ref
            if scope is None and budget == "normal":
                if action == "save" and snapshot_id and archive_id is None:
                    return api.history.save(snapshot_id, name=name)
                if action == "release" and snapshot_id and archive_id is None:
                    ref = api.history.reference(snapshot_id)
                    del api.history.entries[snapshot_id]
                    return {**ref, "released": True, "expires_in_seconds": 0}
                if action == "open" and archive_id and snapshot_id is None:
                    return api.history.open(archive_id)
            raise DomainError(
                "bad_request",
                "Use scope for capture, snapshot_id for save/release, or archive_id for open.",
                "input",
            )

        return await outcome(run(), Reference)

    @mcp.tool(annotations=READ)
    async def list_archives(
        query: Annotated[str, Field(max_length=MAX_ARCHIVE_NAME)] | None = None, cursor: str | None = None
    ) -> Annotated[types.CallToolResult, Outcome[ArchivePage]]:
        """Find saved baselines by a case-insensitive name fragment, newest save first, even offline.
        Pass a cursor alone to continue, or open a returned archive_id with snapshot(action="open").
        """

        async def run():
            if cursor is not None:
                return api.history.page(cursor=cursor, tool="list_archives")
            cancelled = Event()
            try:
                catalog = await asyncio.to_thread(api.history.archive_records, query, cancelled)
            finally:
                cancelled.set()
            return api.history.page(catalog, tool="list_archives")

        return await outcome(run(), ArchivePage)

    @mcp.tool(annotations=READ)
    async def query_graph(
        mode: QueryMode = "summary",
        snapshot_id: str | None = None,
        scope: Scope | None = None,
        node_id: str | None = None,
        target_id: str | None = None,
        node_ids: IdList | None = None,
        text: str | None = None,
        category: str | None = None,
        resource: str | None = None,
        node_type: str | None = None,
        direction: Literal["upstream", "downstream"] = "upstream",
        max_depth: Annotated[int, Field(ge=0, le=12)] = 3,
        max_nodes: Annotated[int, Field(ge=1, le=500)] = 50,
        max_edges: Annotated[int, Field(ge=1, le=2000)] = 256,
        capture_budget: Budget | None = None,
        cursor: str | None = None,
    ) -> Annotated[types.CallToolResult, Outcome[QueryPage]]:
        """Search, summarize, inspect nodes, trace a resource or find a directed path in one snapshot.
        Select a subsystem with scope={"categories":["hacking"]} or scope.group_ids.
        category, text and node_type filter search only. Use node_ids for nodes, node_id for trace or path
        and target_id for path. resource applies to search, resources, trace and path.
        Use resources to count selected ports and physical wires by resource. Pass a resource ID for endpoints
        and transfer eligibility at the sampled tick.
        Use scope.node_ids with radius for a local neighborhood. A manual live read accepts capture_budget.
        Continue a result with its cursor alone.
        Check complete for search coverage and next_cursor for more computed records.
        """

        async def run():
            if cursor is not None:
                return api.history.page(cursor=cursor)
            if mode == "nodes" and not node_ids or mode in {"trace", "path"} and not node_id:
                raise DomainError("bad_request", "Select the start node or set of node IDs first.", "input")
            if mode == "path" and not target_id:
                raise DomainError("bad_request", "Pass a target node ID for a path.", "input")
            selected = scope
            local_walk = (
                snapshot_id is None and selected is None and mode in {"trace", "path"} and bool(node_id)
            )
            if local_walk:
                selected = Scope(node_ids=[node_id], radius=max_depth, include_neighbors=True)
            elif snapshot_id is None and selected is None and mode == "nodes" and node_ids:
                selected = Scope(node_ids=node_ids)
            ref, doc = await api.resolve(snapshot_id, selected, capture_budget)
            index = api.indexed(ref, doc)
            if local_walk and mode == "path" and target_id and target_id not in index.nodes:
                return api.history.page(
                    {
                        "mode": mode,
                        "found": None,
                        "complete": False,
                        "records": [],
                        "limits_hit": ["target_outside_captured_neighborhood"],
                        "snapshot": ref,
                    }
                )
            result = analysis.query_graph_data(
                doc,
                mode,
                index=index,
                node_id=node_id,
                target_id=target_id,
                node_ids=node_ids,
                text=text,
                category=category,
                resource=resource,
                node_type=node_type,
                direction=direction,
                max_depth=max_depth,
                max_nodes=max_nodes,
                max_edges=max_edges,
            )
            return api.history.page({**result, "snapshot": ref})

        return await outcome(run(), QueryPage)

    @mcp.tool(annotations=READ)
    async def compare_snapshots(
        before: str | None = None,
        after: str | None = None,
        capture_budget: Budget | None = None,
        cursor: str | None = None,
    ) -> Annotated[types.CallToolResult, Outcome[DifferencePage]]:
        """Compare a baseline with a compatible snapshot or capture its current scope again.
        Reports topology, group membership, settings, measurements and diagnostic changes.
        A manual capture of the current scope accepts capture_budget.
        """

        async def run():
            if cursor is not None:
                return api.history.page(cursor=cursor, tool="compare_snapshots")
            if not before:
                raise DomainError("bad_request", "Provide a baseline snapshot ID.", "input")
            return await api.compare(before, after, capture_budget)

        return await outcome(run(), DifferencePage)

    @mcp.tool(annotations=LOCAL)
    async def observe(
        ctx: Context,
        action: Literal["start", "read", "stop"],
        scope: Scope | None = None,
        watch_id: str | None = None,
        interval_seconds: Annotated[float, Field(ge=0.25, le=600)] = 2,
        duration_seconds: Annotated[float, Field(gt=0, le=600)] = 60,
        max_samples: Annotated[int, Field(ge=1, le=600)] = 600,
        memory_mib: Annotated[int, Field(ge=1, le=64)] = 16,
        cursor: str | None = None,
    ) -> Annotated[types.CallToolResult, Outcome[WatchPage]]:
        """Sample at start and at intervals strictly before the deadline, up to max_samples.
        Read or stop in the same workspace. Check missed, limits_hit and timestamps before inferring idle frequency."""

        async def run():
            if cursor is not None:
                return api.history.page(cursor=cursor, tool="observe")
            if action == "start" and not watch_id:
                await ctx.report_progress(0, 1, "Waiting for the first observation")
                return await api.watches.start(
                    (scope or Scope()).wire(), interval_seconds, duration_seconds, max_samples, memory_mib
                )
            if not watch_id or scope is not None or action == "start":
                raise DomainError("bad_request", "Use a scope to start or a watch ID to read/stop.", "input")
            if action == "stop":
                return await api.watches.stop(watch_id)
            return api.history.page(api.watches.report(watch_id), tool="observe")

        return await outcome(run(), WatchPage)

    @mcp.tool(annotations=READ)
    async def diagnose(
        snapshot_id: str | None = None,
        scope: Scope | None = None,
        watch_id: str | None = None,
        before: str | None = None,
        budget: dict[str, float] | None = None,
        capture_budget: Budget | None = None,
        cursor: str | None = None,
    ) -> Annotated[types.CallToolResult, Outcome[DiagnosisPage]]:
        """Explain measured constraints, idle states and available upgrades with evidence.
        Use watch_id for sampled persistence. A budget maps in-game currency IDs to spending limits.
        capture_budget controls the cost of a single manual live read.
        """

        async def run():
            if cursor is not None:
                return api.history.page(cursor=cursor, tool="diagnose")
            if watch_id is not None:
                if any(v is not None for v in (snapshot_id, scope, before, budget, capture_budget)):
                    raise DomainError(
                        "bad_request", "Pass a watch ID alone to explain its observations.", "input"
                    )
                return api.history.page(api.watches.report(watch_id, findings_only=True), tool="diagnose")
            base = api.history.get(before, "snapshot")[0] if before is not None else None
            ref, doc = await api.resolve(snapshot_id, scope, capture_budget)
            return api.history.page(
                {**analysis.diagnose_data(doc, before=base, budget=budget), "snapshot": ref}, tool="diagnose"
            )

        return await outcome(run(), DiagnosisPage)

    @mcp.resource("upload-labs://help/measurements", mime_type="text/plain")
    def measurements() -> str:
        """Meaning and limits of port observations on the supported game build."""
        return (
            "count can denote stock, power or progress. On a stock Process.resources input, required is the "
            "portion size. For hacker experience it is a level threshold. production can be nominal. "
            "Zero is measured. Read metrics.state and unit before using a value. A physical output can have "
            "inactive recipients. Compare observations within one desktop generation and use watch coverage."
        )

    @mcp.resource("upload-labs://catalog/{resource_id}", mime_type="application/json")
    async def resource_entry(resource_id: str) -> str:
        """Read one resource definition from the running game, including entries added by mods."""
        return compact(await api.request("get_resource_info", resource_id=resource_id))
