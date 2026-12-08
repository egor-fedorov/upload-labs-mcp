"""Process-local retained results and explicit, versioned offline archives."""

import fcntl
import json
import os
import re
import secrets
import sys
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from .contracts import DomainError, SnapshotDoc
from .graph_analysis import GraphIndex
from .transport import strict_json

MAX_SNAPSHOT = 8 * 1024 * 1024
MEMORY_LIMIT = 64 * 1024 * 1024
ARCHIVE_LIMIT = 128 * 1024 * 1024
PAGE_LIMIT = 16 * 1024


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def memory_size(value) -> int:
    """Charge Python containers and their contents once per retained entry."""
    seen = set()
    stack = [value]
    size = 0
    while stack:
        item = stack.pop()
        key = id(item)
        if key in seen:
            continue
        seen.add(key)
        size += sys.getsizeof(item)
        if isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, (list, tuple, set, frozenset, deque)):
            stack.extend(item)
        elif hasattr(item, "__dict__"):
            stack.append(vars(item))
    return size


def wire_size(data) -> int:
    text = compact({"data": data})
    return 256 + len(text.encode()) + len(compact(text).encode())


@dataclass
class Entry:
    value: object
    size: int
    expires: float
    kind: str
    index: GraphIndex | None = None


class History:
    def __init__(self, *, clock=time.monotonic, memory_limit=MEMORY_LIMIT, state_dir=None):
        self.clock = clock
        self.limit = memory_limit
        self.directory = state_dir
        self.entries: dict[str, Entry] = {}

    def sweep(self):
        now = self.clock()
        for key in list(self.entries):
            if self.entries[key].expires <= now:
                del self.entries[key]

    def put(self, value, kind, ttl=900, limit=32):
        self.sweep()
        if sum(item.kind == kind for item in self.entries.values()) >= limit:
            raise DomainError(
                "capacity_exceeded", f"The {kind} capacity is full. Wait for expiry.", "history"
            )
        size = memory_size(value)
        if size + sum(item.size for item in self.entries.values()) > self.limit:
            raise DomainError(
                "capacity_exceeded", "Select a smaller scope to fit the history memory budget.", "history"
            )
        key = secrets.token_hex(16)
        self.entries[key] = Entry(value, size, self.clock() + ttl, kind)
        return key

    def get(self, key, kind):
        self.sweep()
        item = self.entries.get(key)
        if item is None or item.kind != kind:
            raise DomainError(f"{kind}_expired", f"Unknown or expired {kind} in this MCP process.", "history")
        return item.value

    def capture(self, doc, source):
        if len(compact(doc).encode()) > MAX_SNAPSHOT:
            raise DomainError("capture_too_large", "Select a smaller snapshot (8 MiB maximum).", "history")
        key = self.put((doc, source), "snapshot")
        return self.reference(key, source)

    def reference(self, key, source=None):
        doc, origin = self.get(key, "snapshot")
        stamp = datetime.fromisoformat(doc["captured_at"].replace("Z", "+00:00"))
        assert stamp.tzinfo is not None  # SnapshotDoc validates the UTC offset.
        return {
            "snapshot_id": key,
            "schema_version": 1,
            "session_id": doc["session_id"],
            "desktop_id": doc["desktop_id"],
            "phase": doc["phase"],
            "tick": doc["tick"],
            "game_version": doc["game_version"],
            "captured_at": doc["captured_at"],
            **{k: doc[k] for k in ("capture_us", "serialize_us", "sim_time", "time_multiplier") if k in doc},
            "monotonic_ms": doc["monotonic_ms"],
            "scope": doc["scope"],
            "source": source or ("imported" if origin == "imported" else "retained"),
            "age_seconds": max(0.0, (datetime.now(timezone.utc) - stamp).total_seconds()),
            "node_count": len(doc["nodes"]) - len(doc["external_node_ids"]),
            "external_count": len(doc["external_node_ids"]),
            "connection_count": len(doc["connections"]),
            "expires_in_seconds": max(0, int(self.entries[key].expires - self.clock())),
        }

    def page(self, result=None, cursor=None, *, tool="query_graph"):
        if cursor:
            token, _, offset = cursor.partition(".")
            if not re.fullmatch(r"[0-9]{1,9}", offset):
                raise DomainError("cursor_expired", "Use the cursor from this query.", "history")
            start = int(offset)
            owner, result = self.get(token, "cursor")
            if owner != tool:
                raise DomainError(
                    "cursor_expired", "Continue this cursor with the tool that created it.", "history"
                )
        else:
            start, token = 0, ""
        if result is None:
            raise DomainError("bad_request", "Provide a result or continuation cursor.", "history")
        records = result["records"]
        if cursor and not 0 <= start < len(records):
            raise DomainError("cursor_expired", "The page offset is outside this result.", "history")
        data = {k: v for k, v in result.items() if k != "records"}
        data.update(
            complete=result.get("complete", True),
            offset=start,
            total_records=len(records),
            records=[],
            next_cursor="f" * 32 + ".999999999",
        )
        # The reserve includes the RPC wrapper as well as an ordinary request ID.
        budget = wire_size(data)
        if budget > PAGE_LIMIT:
            raise DomainError("record_too_large", "Query metadata exceeds the page limit.", "output")
        for index in range(start, len(records)):
            record = records[index]
            encoded = compact(record)
            cost = len(encoded.encode()) + len(compact(encoded).encode()) + 2
            if budget + cost > PAGE_LIMIT:
                if not data["records"]:
                    raise DomainError(
                        "record_too_large",
                        "One record exceeds a page. Narrow the requested detail.",
                        "output",
                    )
                break
            data["records"].append(record)
            budget += cost
        end = start + len(data["records"])
        if end < len(records):
            if not token:
                token = self.put((tool, result), "cursor", ttl=120)
            data["next_cursor"] = f"{token}.{end}"
        else:
            data["next_cursor"] = None
        return data

    def archive_dir(self):
        base = (
            self.directory
            or Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "upload-labs-mcp"
        )
        return Path(base) / "snapshots"

    def save(self, snapshot_id):
        doc, _ = self.get(snapshot_id, "snapshot")
        blob = compact(doc).encode()
        directory = self.archive_dir()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        archive_id = secrets.token_hex(16)
        with (directory / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if sum(p.stat().st_size for p in directory.glob("*.json")) + len(blob) > ARCHIVE_LIMIT:
                raise DomainError(
                    "archive_full", "Remove an exported snapshot to free archive space.", "archive"
                )
            path = directory / (archive_id + ".tmp")
            try:
                with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
                    stream.write(blob)
                    stream.flush()
                    os.fsync(stream.fileno())
                path.replace(directory / (archive_id + ".json"))
            finally:
                path.unlink(missing_ok=True)
        return {**self.reference(snapshot_id), "archive_id": archive_id}

    def open(self, archive_id):
        if not re.fullmatch(r"[0-9a-f]{32}", archive_id or ""):
            raise DomainError(
                "archive_invalid", "Expected an archive ID returned by snapshot(save).", "archive"
            )
        path = self.archive_dir() / (archive_id + ".json")
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
                import stat

                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError("Expected a regular snapshot file")
                data = stream.read(MAX_SNAPSHOT + 1)
            if len(data) > MAX_SNAPSHOT:
                raise ValueError("Archive exceeds 8 MiB")
            doc = strict_json(data)
            SnapshotDoc.model_validate(doc)
        except FileNotFoundError as exc:
            raise DomainError(
                "archive_not_found", "This archive does not exist in the state directory.", "archive"
            ) from exc
        except (ValueError, RecursionError, ValidationError, OSError) as exc:
            raise DomainError(
                "archive_invalid", "Expected a valid version 1 snapshot in a bounded JSON file.", "archive"
            ) from exc
        return {**self.capture(doc, "imported"), "archive_id": archive_id}
