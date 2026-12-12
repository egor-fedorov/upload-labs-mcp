"""Finite, process-owned observations sampled on monotonic wall-clock deadlines."""

import asyncio
import math
from collections import Counter

from .analysis import finding_identity
from .contracts import DomainError
from .history import memory_size
from .settings import BridgeError


def elapsed_slots(elapsed, duration, interval, cap):
    """Count fully elapsed slots, excluding the endpoint and any beyond the cap."""
    if elapsed < duration:
        return min(cap, math.floor(elapsed / interval))
    return min(cap, max(1, math.ceil(duration / interval - 1e-12)))


class Observations:
    def __init__(self, history, capture, diagnose):
        self.history = history
        self.capture = capture
        self.diagnose = diagnose
        self.tasks = {}
        self.starting = set()

    async def close(self):
        tasks = list(self.tasks.values()) + list(self.starting)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
        self.starting.clear()

    async def start(self, scope, interval, duration, max_samples, memory_mib=16):
        if not (0.25 <= interval <= 600 and 0 < duration <= 600 and 1 <= max_samples <= 600):
            raise DomainError(
                "bad_request",
                "Use an interval of at least 0.25 s, duration up to 600 s and up to 600 samples.",
                "input",
            )
        if not 1 <= memory_mib <= 64:
            raise DomainError("bad_request", "Select an observation memory budget of 1 to 64 MiB.", "input")
        if len(self.tasks) + len(self.starting) >= 4:
            raise DomainError("capacity_exceeded", "Four observations are already active.", "observation")
        state = {
            "status": "running",
            "scope": scope,
            "interval_seconds": interval,
            "duration_seconds": duration,
            "max_samples": max_samples,
            "memory_limit_bytes": memory_mib * 1024 * 1024,
            "samples": 0,
            "missed": 0,
            "rows": [],
            "reason": None,
            "started": self.history.clock(),
            "ticks": set(),
            "context": None,
        }
        key = self.history.put(state, "watch", ttl=math.inf)
        request = asyncio.current_task()
        self.starting.add(request)
        try:
            # Await the first read so cancellation during start cannot orphan a task.
            await self.sample(key, state)
            if state["status"] == "running":
                self.tasks[key] = asyncio.create_task(self.run(key, state))
            return self.info(key, state)
        except BaseException:
            self.history.entries.pop(key, None)
            raise
        finally:
            self.starting.discard(request)

    def append(self, key, state, row):
        charge = memory_size(row) + 128
        self.history.sweep()
        if (
            self.history.entries[key].size + charge > state["memory_limit_bytes"]
            or sum(item.size for item in self.history.entries.values()) + charge > self.history.limit
        ):
            self.finish(key, state, "memory_limit")
            return False
        state["rows"].append(row)
        self.history.entries[key].size += charge
        return True

    def finish(self, key, state, reason):
        state["status"] = "stopped"
        state["reason"] = reason
        state["finished"] = self.history.clock()
        self.history.entries[key].expires = self.history.clock() + 900

    def record_missed(self, key, state, elapsed):
        slots = elapsed_slots(
            elapsed, state["duration_seconds"], state["interval_seconds"], state["max_samples"]
        )
        skipped = slots - state["samples"] - state["missed"]
        if skipped > 0:
            state["missed"] += skipped
            self.append(
                key,
                state,
                {"kind": "gap", "reason": "deadline_missed", "intervals": skipped, "at_seconds": elapsed},
            )

    def expired(self, key, state):
        duration = state["duration_seconds"]
        now = self.history.clock()
        if now < state["started"] + duration:
            return False
        self.record_missed(key, state, max(duration, now - state["started"]))
        if state["status"] == "running":
            self.finish(key, state, "duration")
        return True

    async def sample(self, key, state):
        from .analysis import AnalysisError

        try:
            doc = await self.capture(state["scope"], "normal")
            if self.expired(key, state):
                return
            context = (doc["session_id"], doc["desktop_id"])
            if state["context"] and context != state["context"]:
                self.finish(key, state, "stale_session")
                return
            state["context"] = context
            tick = doc["tick"]
            if tick in state["ticks"]:
                state["missed"] += 1
                self.append(key, state, {"kind": "gap", "reason": "duplicate_tick", "tick": tick})
                return
            diagnosis = self.diagnose(doc)
            findings = [r for r in diagnosis["records"] if r.get("kind") == "finding"]
            row = {
                "kind": "sample",
                "tick": tick,
                "captured_at": doc["captured_at"],
                "monotonic_ms": doc["monotonic_ms"],
                "sim_time": doc.get("sim_time"),
                "speed": doc.get("time_multiplier"),
                "findings": findings,
                "rule_limits": diagnosis.get("limits_hit", []),
                "rule_coverage": diagnosis.get("coverage"),
                "states": {
                    n["id"]: {
                        "paused": n.get("paused"),
                        "processing": n.get("settings", {}).get("processing"),
                    }
                    for n in doc["nodes"]
                    if n.get("ports") is not None
                },
                "metrics": self.metrics(doc),
            }
            if not self.expired(key, state) and self.append(key, state, row):
                state["ticks"].add(tick)
                state["samples"] += 1
        except (BridgeError, DomainError, AnalysisError) as exc:
            if self.expired(key, state):
                return
            code = getattr(exc, "reason", None) or getattr(exc, "code", "bridge_error")
            state["missed"] += 1
            self.append(
                key,
                state,
                {"kind": "gap", "at_seconds": self.history.clock() - state["started"], "reason": code},
            )
            if state["status"] == "running" and code not in {
                "capture_budget_exceeded",
                "capture_busy",
                "timeout",
            }:
                self.finish(key, state, code)

    @staticmethod
    def metrics(doc):
        rows = []
        for n in doc["nodes"]:
            for port in n.get("ports") or ():
                metrics = port.get("metrics", {})
                rows.append(
                    {
                        "node_id": n["id"],
                        "port_id": port["id"],
                        "resource": port.get("resource"),
                        "values": {k: port[k] for k in ("count", "required", "production") if k in port},
                        "metrics": metrics,
                    }
                )
        return rows

    async def run(self, key, state):
        try:
            deadline = state["started"] + state["duration_seconds"]
            while state["status"] == "running":
                used = state["samples"] + state["missed"]
                if used >= state["max_samples"]:
                    self.finish(key, state, "sample_limit")
                    break
                due = state["started"] + used * state["interval_seconds"]
                await asyncio.sleep(max(0, min(due, deadline) - self.history.clock()))
                if self.expired(key, state):
                    break
                now = self.history.clock()
                if now < due:
                    continue
                self.record_missed(key, state, now - state["started"])
                if state["status"] == "running" and state["samples"] + state["missed"] < state["max_samples"]:
                    await self.sample(key, state)
        except asyncio.CancelledError:
            self.finish(key, state, "cancelled")
            raise
        except Exception:
            self.finish(key, state, "sampling_failed")
        finally:
            self.tasks.pop(key, None)

    @staticmethod
    def info(key, state):
        return {
            "watch_id": key,
            **{
                k: state[k]
                for k in (
                    "status",
                    "reason",
                    "samples",
                    "missed",
                    "scope",
                    "duration_seconds",
                    "interval_seconds",
                    "max_samples",
                    "memory_limit_bytes",
                )
            },
            "unique_ticks": len(state["ticks"]),
            "session_context": state["context"],
        }

    async def stop(self, key):
        state = self.history.get(key, "watch")
        if task := self.tasks.get(key):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.tasks.pop(key, None)
            self.finish(key, state, "requested")
        return self.info(key, state)

    def report(self, key, *, findings_only=False):
        state = self.history.get(key, "watch")
        info = self.info(key, state)
        info["elapsed_seconds"] = state.get("finished", self.history.clock()) - state["started"]
        samples = [row for row in state["rows"] if row["kind"] == "sample"]
        info["observed_from"] = samples[0]["captured_at"] if samples else None
        info["observed_until"] = samples[-1]["captured_at"] if samples else None
        records = []
        if findings_only:
            counts = Counter()
            examples = {}
            for row in samples:
                in_sample = set()
                for finding in row["findings"]:
                    identity = finding_identity(finding)
                    examples[identity] = finding
                    in_sample.add(identity)
                counts.update(in_sample)
            records.extend(observed_activity(state["rows"]))
            for identity, example in examples.items():
                records.append(
                    {**example, "observed_samples": counts[identity], "successful_samples": len(samples)}
                )
        else:
            for row in state["rows"]:
                records.append({k: v for k, v in row.items() if k not in {"findings", "metrics", "states"}})
                if row["kind"] == "sample":
                    for node, flags in row["states"].items():
                        records.append({"kind": "node_state", "tick": row["tick"], "node_id": node, **flags})
                    records.extend(
                        {"kind": "measurement", "tick": row["tick"], **metric} for metric in row["metrics"]
                    )
        reasons = []
        if state["missed"]:
            reasons.append("sample_gaps")
        if state["status"] == "running":
            reasons.append("in_progress")
        elif state["reason"] not in {"sample_limit", "duration"}:
            reasons.append(state["reason"])
        if findings_only:
            restricted = Counter(reason for row in samples for reason in row["rule_limits"])
            info["samples_with_rule_limit"] = dict(sorted(restricted.items()))
            reasons.extend(sorted(restricted))
        return {**info, "complete": not reasons, "limits_hit": reasons, "records": records}


def observed_activity(rows):
    """Count sampled process states and stock changes across consecutive usable observations."""
    activity = {}
    trends = {}
    previous = None
    previous_stock = {}
    for row in rows:
        if row["kind"] != "sample":
            previous = None
            previous_stock.clear()
            continue
        for node, flags in row["states"].items():
            if flags["processing"] is None:
                continue
            record = activity.setdefault(
                node,
                {
                    "kind": "process_observation",
                    "node_id": node,
                    "first_tick": row["tick"],
                    "observed_samples": 0,
                    "processing_samples": 0,
                    "idle_samples": 0,
                    "paused_samples": 0,
                    "unknown_pause_samples": 0,
                },
            )
            record["observed_samples"] += 1
            if flags["paused"] is None:
                record["unknown_pause_samples"] += 1
            elif flags["paused"]:
                record["paused_samples"] += 1
            else:
                record["processing_samples" if flags["processing"] else "idle_samples"] += 1
            record["last_tick"] = row["tick"]

        stock = {}
        for port in row["metrics"]:
            metric = port["metrics"].get("count", {})
            if metric.get("kind") != "stock" or not metric.get("unit"):
                continue
            value = port["values"].get("count")
            if metric["state"] == "exact_integer":
                value = int(metric["exact"])
            elif metric["state"] != "observed" or type(value) not in (int, float):
                continue
            if row["states"][port["node_id"]]["paused"] is False:
                key = (port["node_id"], port["port_id"], port["resource"], metric["unit"])
                stock[key] = value
        # A stock delta measures inventory between observations. The producer's
        # output rate and any intermediate fills, drains or resets are unknown.
        if (
            previous
            and row["tick"] > previous["tick"]
            and row["monotonic_ms"] > previous["monotonic_ms"]
            and row["speed"] is not None
            and row["speed"] == previous["speed"]
            and row["speed"] > 0
            and row["sim_time"] is not None
            and previous["sim_time"] is not None
            and row["sim_time"] > previous["sim_time"]
        ):
            for key in stock.keys() & previous_stock.keys():
                record = trends.setdefault(
                    key,
                    {
                        "kind": "stock_observation",
                        "node_id": key[0],
                        "port_id": key[1],
                        "resource": key[2],
                        "unit": key[3],
                        "first_tick": previous["tick"],
                        "increased": 0,
                        "decreased": 0,
                        "unchanged": 0,
                    },
                )
                old, new = previous_stock[key], stock[key]
                direction = "increased" if new > old else "decreased" if new < old else "unchanged"
                record[direction] += 1
                record["last_tick"] = row["tick"]
        previous, previous_stock = row, stock
    return [activity[k] for k in sorted(activity)] + [trends[k] for k in sorted(trends, key=str)]
