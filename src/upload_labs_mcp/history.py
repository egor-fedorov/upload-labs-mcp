"""Process-local retained results and explicit, versioned offline archives."""

import heapq
import json
import os
import re
import secrets
import stat
import sys
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

from pydantic import ValidationError

from .contracts import DomainError, SnapshotDoc
from .graph_analysis import GraphIndex
from .transport import strict_json

MAX_SNAPSHOT = 8 * 1024 * 1024
MEMORY_LIMIT = 64 * 1024 * 1024
ARCHIVE_LIMIT = 128 * 1024 * 1024
PAGE_LIMIT = 16 * 1024
ARCHIVE_ID = re.compile(r"[0-9a-f]{32}")
MAX_ARCHIVE_NAME = 128
MAX_ARCHIVE_MATCHES = 4096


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


def _is_regular(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _open_existing(path: Path, flags: int) -> int:
    if sys.platform == "win32":
        # Windows has no O_NOFOLLOW. Reject reparse points, then verify the
        # identity of the opened handle before reading or locking it.
        before = path.lstat()
        if not _is_regular(before):
            raise OSError("Expected a regular archive file")
        flags |= os.O_BINARY
    else:
        before = None
        flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        if not _is_regular(opened) or (before is not None and not os.path.samestat(before, opened)):
            raise OSError("Expected the same regular archive file")
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def _archive_lock(directory: Path):
    path = directory / ".lock"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    except FileExistsError:
        fd = _open_existing(path, os.O_RDWR)
    try:
        if sys.platform == "win32":
            import msvcrt

            # A byte-range lock may extend beyond EOF on an empty lock file.
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _read_file(path: Path, limit: int) -> bytes:
    with os.fdopen(_open_existing(path, os.O_RDONLY), "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Archive file exceeds its size limit")
    return data


def _write_file(path: Path, blob: bytes) -> None:
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
        stream.write(blob)
        stream.flush()
        os.fsync(stream.fileno())


def _archive_name(name: str | None) -> str | None:
    if name is None:
        return None
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > MAX_ARCHIVE_NAME
        or not name.isprintable()
    ):
        raise DomainError("bad_request", "Use a printable archive name of 1 to 128 characters.", "input")
    return name.strip()


def _read_metadata(path: Path) -> tuple[str | None, str | None, bool]:
    try:
        metadata = strict_json(_read_file(path.with_suffix(".meta"), 2048))
        if not isinstance(metadata, dict):
            raise ValueError("Invalid archive metadata")
        captured_at = metadata["captured_at"]
        if not isinstance(captured_at, str) or datetime.fromisoformat(captured_at).utcoffset() is None:
            raise ValueError("Invalid capture timestamp")
        return _archive_name(metadata["name"]), captured_at, True
    except FileNotFoundError:
        # Older archives consist of just the JSON document.
        return None, None, True
    except (ValueError, KeyError, OSError, RecursionError):
        return None, None, False


def _archive_usage(directory: Path) -> int:
    used = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            path = Path(entry.path)
            # The exclusive lock also protects cleanup after an interrupted save or manual removal.
            if ARCHIVE_ID.fullmatch(path.stem) and (
                path.suffix == ".tmp" or (path.suffix == ".meta" and not path.with_suffix(".json").exists())
            ):
                path.unlink(missing_ok=True)
            elif path.suffix in {".json", ".meta"}:
                try:
                    used += entry.stat(follow_symlinks=False).st_size
                except FileNotFoundError:
                    continue
    return used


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
        self._pending: ContextVar[list[str] | None] = ContextVar("pending_result_handles", default=None)

    @contextmanager
    def pending_handles(self):
        """Own handles created by this request until its complete response is valid."""
        created: list[str] = []
        previous = self._pending.set(created)
        try:
            yield created.clear
        finally:
            self._pending.reset(previous)
            for key in created:
                self.entries.pop(key, None)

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
        pending = self._pending.get()
        if pending is not None and kind in {"snapshot", "cursor"}:
            pending.append(key)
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
        evaluated = datetime.now(timezone.utc)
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
            "evaluated_at": evaluated.isoformat().replace("+00:00", "Z"),
            "age_seconds": max(0.0, (evaluated - stamp).total_seconds()),
            "node_count": len(doc["nodes"]) - len(doc["external_node_ids"]),
            "external_count": len(doc["external_node_ids"]),
            "connection_count": len(doc["connections"]),
            "expires_in_seconds": max(0, int(self.entries[key].expires - self.clock())),
        }

    def page(self, result=None, cursor=None, *, tool="query_graph"):
        if cursor is not None:
            if not cursor:
                raise DomainError("bad_request", "Expected a nonempty continuation cursor.", "input")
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
        if self.directory is not None:
            base = Path(self.directory)
        elif sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Upload Labs MCP"
        else:
            base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "upload-labs-mcp"
        directory = base / "snapshots"
        try:
            info = directory.lstat()
        except FileNotFoundError:
            return directory
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("Expected an archive directory without a symbolic link or reparse point")
        return directory

    def save(self, snapshot_id, name=None):
        name = _archive_name(name)
        doc, _ = self.get(snapshot_id, "snapshot")
        reference = self.reference(snapshot_id)
        blob = compact(doc).encode()
        capture_time = datetime.fromisoformat(doc["captured_at"].replace("Z", "+00:00")).isoformat()
        metadata = compact({"name": name, "captured_at": capture_time}).encode()
        directory = self.archive_dir()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _archive_lock(directory):
            if _archive_usage(directory) + len(blob) + len(metadata) > ARCHIVE_LIMIT:
                raise DomainError(
                    "archive_full", "Remove an exported snapshot to free archive space.", "archive"
                )
            archive_id = secrets.token_hex(16)
            path = directory / (archive_id + ".json")
            if os.path.lexists(path):
                raise DomainError("archive_io", "Archive ID collision. Retry the save.", "archive")
            stage = path.with_suffix(".tmp")
            sidecar = path.with_suffix(".meta")
            try:
                _write_file(stage, blob)
                _write_file(sidecar, metadata)
                # The JSON file is the commit marker a listing or open operation can observe.
                stage.replace(path)
            except BaseException:
                stage.unlink(missing_ok=True)
                if not path.exists():
                    sidecar.unlink(missing_ok=True)
                raise
        return {**reference, "archive_id": archive_id, "name": name}

    def archive_records(self, query: str | None = None, cancelled: Event | None = None) -> dict:
        # Scan every name but retain only the newest matches, independent of filesystem order.
        newest: list[tuple[int, str, str | None, str | None]] = []
        matched = unreadable = 0
        search = (query or "").casefold()
        try:
            files = os.scandir(self.archive_dir())
        except FileNotFoundError:
            return {"records": [], "complete": True, "matched": 0, "unreadable_metadata": 0, "limits_hit": []}
        with files:
            for entry in files:
                if cancelled is not None and cancelled.is_set():
                    raise DomainError("cancelled", "Archive search cancelled.", "archive")
                path = Path(entry.path)
                if path.suffix != ".json" or not ARCHIVE_ID.fullmatch(path.stem):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if not _is_regular(info):
                    continue
                name, captured_at, valid = _read_metadata(path)
                if not valid:
                    unreadable += 1
                if search and search not in (name or "").casefold():
                    continue
                matched += 1
                item = (info.st_mtime_ns, path.stem, name, captured_at)
                if len(newest) < MAX_ARCHIVE_MATCHES:
                    heapq.heappush(newest, item)
                else:
                    heapq.heappushpop(newest, item)
        limits_hit = []
        if matched > len(newest):
            limits_hit.append("max_archives")
        if unreadable:
            limits_hit.append("unreadable_metadata")
        records = [
            {
                "archive_id": archive_id,
                "name": name,
                "captured_at": captured_at,
                "saved_at": datetime.fromtimestamp(mtime / 1e9, timezone.utc).isoformat(
                    timespec="microseconds"
                ),
            }
            for mtime, archive_id, name, captured_at in sorted(newest, reverse=True)
        ]
        return {
            "records": records,
            "matched": matched,
            "unreadable_metadata": unreadable,
            "complete": not limits_hit,
            "limits_hit": limits_hit,
        }

    def open(self, archive_id):
        if not ARCHIVE_ID.fullmatch(archive_id or ""):
            raise DomainError(
                "archive_invalid",
                "Expected an archive ID returned by snapshot(save) or list_archives.",
                "archive",
            )
        path = self.archive_dir() / (archive_id + ".json")
        try:
            data = _read_file(path, MAX_SNAPSHOT)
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
        name, _, _ = _read_metadata(path)
        return {**self.capture(doc, "imported"), "archive_id": archive_id, "name": name}
