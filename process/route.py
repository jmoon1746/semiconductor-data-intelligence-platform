"""Synthetic process route model and deterministic lot scheduler (ADR-014).

Pure functions only — no DB access — so scheduling and validation are unit-testable.

Scheduling rule (deterministic):
  - Lots are released at their v1 ``lot.start_time``.
  - Lot-steps are dispatched in order of (ready time, release rank, step_seq): FIFO per step.
  - A step whose equipment type equals the type of the lot's v1 ``equipment_id`` is pinned to that tool
    (v1 continuity). Otherwise the tool that can start earliest is chosen; ties break on a seeded hash.
  - A tool never starts a step before it has finished the previous one, so overlaps are impossible by
    construction. ``validate`` re-checks this independently.
"""
from __future__ import annotations

import hashlib
import heapq
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

ROUTE_CODE = "R-SYN-6"
ROUTE_VERSION = 1
ROUTE_DESCRIPTION = (
    "Synthetic simplified 6-step route PHOTO→ETCH→DEPO→CMP→IMPL→FURN. "
    "Not a real fab process order (ADR-014)."
)
GENERATOR = "process.route"
GENERATOR_VERSION = "route-gen-v1"


@dataclass(frozen=True)
class RouteStep:
    step_seq: int
    step_code: str
    equipment_type: str
    nominal_minutes: int
    transfer_minutes: int = 5
    nominal_parameters: Tuple[Tuple[str, str], ...] = ()


# Durations keep each type's utilisation below 100 % for 252 lots/day on 3 tools (ADR-014 대안 표).
R_SYN_6: Tuple[RouteStep, ...] = (
    RouteStep(1, "PHOTO", "Photolithography", 12),
    RouteStep(2, "ETCH", "Etcher", 14),
    RouteStep(3, "DEPO", "Deposition", 15),
    RouteStep(4, "CMP", "CMP", 12),
    RouteStep(5, "IMPL", "Ion Implanter", 10),
    RouteStep(6, "FURN", "Furnace", 15),
)


@dataclass(frozen=True)
class Tool:
    equipment_id: int
    equipment_code: str
    equipment_type: str


@dataclass(frozen=True)
class LotRelease:
    lot_id: int
    lot_code: str
    recipe_id: int
    release_time: datetime
    v1_equipment_id: int


@dataclass(frozen=True)
class StepRecord:
    lot_id: int
    step_seq: int
    equipment_id: int
    recipe_id: int
    queue_entered_at: datetime
    start_time: datetime
    end_time: datetime
    pinned_from_v1: bool


class RouteError(ValueError):
    pass


def stable_u64(*parts) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def check_route(steps: Sequence[RouteStep], tools: Iterable[Tool]) -> None:
    seqs = [s.step_seq for s in steps]
    if not steps or seqs != list(range(1, len(steps) + 1)):
        raise RouteError(f"step_seq must be 1..n without gaps, got {seqs}")
    types = {t.equipment_type for t in tools}
    missing = sorted({s.equipment_type for s in steps} - types)
    if missing:
        raise RouteError(f"no tools for equipment types {missing}")
    for s in steps:
        if s.nominal_minutes <= 0 or s.transfer_minutes < 0:
            raise RouteError(f"invalid durations in step {s.step_seq}")


def schedule(lots: Sequence[LotRelease], tools: Sequence[Tool], steps: Sequence[RouteStep],
             seed: int) -> List[StepRecord]:
    """Assign every lot to every route step. Same inputs + seed → identical output."""
    check_route(steps, tools)
    tool_by_id: Dict[int, Tool] = {t.equipment_id: t for t in tools}
    by_type: Dict[str, List[Tool]] = {}
    for t in sorted(tools, key=lambda t: t.equipment_id):
        by_type.setdefault(t.equipment_type, []).append(t)

    order = sorted(lots, key=lambda l: (l.release_time, l.lot_id))
    if len({l.lot_id for l in order}) != len(order):
        raise RouteError("duplicate lot_id in input")
    free_at: Dict[int, datetime] = {}
    heap: List[Tuple[datetime, int, int]] = [(lot.release_time, rank, 0) for rank, lot in enumerate(order)]
    heapq.heapify(heap)
    out: List[StepRecord] = []

    while heap:
        ready, rank, idx = heapq.heappop(heap)
        lot, step = order[rank], steps[idx]
        v1_tool = tool_by_id.get(lot.v1_equipment_id)
        pinned = v1_tool is not None and v1_tool.equipment_type == step.equipment_type
        if pinned:
            tool = v1_tool
        else:
            tool = min(by_type[step.equipment_type],
                       key=lambda t: (max(ready, free_at.get(t.equipment_id, ready)),
                                      stable_u64(seed, lot.lot_code, step.step_seq, t.equipment_code)))
        start = max(ready, free_at.get(tool.equipment_id, ready))
        end = start + timedelta(minutes=step.nominal_minutes)
        free_at[tool.equipment_id] = end
        out.append(StepRecord(lot.lot_id, step.step_seq, tool.equipment_id, lot.recipe_id,
                              ready, start, end, pinned))
        if idx + 1 < len(steps):
            nxt = steps[idx + 1]
            heapq.heappush(heap, (end + timedelta(minutes=nxt.transfer_minutes), rank, idx + 1))
    out.sort(key=lambda r: (r.lot_id, r.step_seq))
    return out


@dataclass
class ValidationResult:
    overlaps: List[Tuple[int, int, int]] = field(default_factory=list)       # (equipment_id, lot_id, step_seq)
    order_violations: List[Tuple[int, int, str]] = field(default_factory=list)  # (lot_id, step_seq, kind)

    @property
    def ok(self) -> bool:
        return not self.overlaps and not self.order_violations


def validate(records: Sequence[StepRecord], tools: Sequence[Tool], steps: Sequence[RouteStep],
             lots: Optional[Sequence[LotRelease]] = None) -> ValidationResult:
    """Independent re-check of the invariants the DB views also enforce."""
    res = ValidationResult()
    type_of = {t.equipment_id: t.equipment_type for t in tools}
    step_type = {s.step_seq: s.equipment_type for s in steps}
    by_tool: Dict[int, List[StepRecord]] = {}
    by_lot: Dict[int, List[StepRecord]] = {}
    for r in records:
        by_tool.setdefault(r.equipment_id, []).append(r)
        by_lot.setdefault(r.lot_id, []).append(r)
    for eq, rs in by_tool.items():
        rs.sort(key=lambda r: (r.start_time, r.lot_id, r.step_seq))
        latest_end = None
        for r in rs:
            if latest_end is not None and r.start_time < latest_end:
                res.overlaps.append((eq, r.lot_id, r.step_seq))
            latest_end = r.end_time if latest_end is None else max(latest_end, r.end_time)
    release = {l.lot_id: l.release_time for l in lots} if lots is not None else {}
    expected = [s.step_seq for s in steps]
    for lot_id, rs in by_lot.items():
        rs.sort(key=lambda r: r.step_seq)
        if [r.step_seq for r in rs] != expected:
            res.order_violations.append((lot_id, -1, "incomplete_route"))
        prev = None
        for r in rs:
            if type_of.get(r.equipment_id) != step_type.get(r.step_seq):
                res.order_violations.append((lot_id, r.step_seq, "equipment_type_mismatch"))
            if not (r.queue_entered_at <= r.start_time < r.end_time):
                res.order_violations.append((lot_id, r.step_seq, "time_order"))
            if prev is not None and r.queue_entered_at < prev.end_time:
                res.order_violations.append((lot_id, r.step_seq, "starts_before_previous_step_ends"))
            prev = r
        if lot_id in release and rs and rs[0].queue_entered_at < release[lot_id]:
            res.order_violations.append((lot_id, rs[0].step_seq, "before_release"))
    if lots is not None:
        for missing in sorted(set(release) - set(by_lot)):
            res.order_violations.append((missing, -1, "lot_not_scheduled"))
    return res


HASH_VERSION = 2


def records_hash(records: Iterable[StepRecord]) -> str:
    """Order-independent content hash (v2): full-precision UTC timestamps (review A R1-F3)."""
    h = hashlib.sha256()
    for r in sorted(records, key=lambda r: (r.lot_id, r.step_seq)):
        h.update(f"{r.lot_id}|{r.step_seq}|{r.equipment_id}|{r.recipe_id}|"
                 f"{_iso(r.queue_entered_at)}|{_iso(r.start_time)}|{_iso(r.end_time)}|{int(r.pinned_from_v1)}\n"
                 .encode())
    return h.hexdigest()


def records_hash_legacy(records: Iterable[StepRecord]) -> str:
    """v1 hash (whole seconds). Kept only to check hashes stored before HASH_VERSION 2 — not sufficient alone."""
    h = hashlib.sha256()
    for r in sorted(records, key=lambda r: (r.lot_id, r.step_seq)):
        h.update(f"{r.lot_id}|{r.step_seq}|{r.equipment_id}|{r.recipe_id}|"
                 f"{int(r.queue_entered_at.timestamp())}|{int(r.start_time.timestamp())}|"
                 f"{int(r.end_time.timestamp())}|{int(r.pinned_from_v1)}\n".encode())
    return h.hexdigest()


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise RouteError("naive datetime in step record")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def route_definition_diff(have: Sequence[Mapping], want: Sequence[Mapping]) -> List[str]:
    """Differences between a stored route definition and the expected one (empty = identical)."""
    diffs = []
    if len(have) != len(want):
        diffs.append(f"step count {len(have)} != {len(want)}")
    for h, w in zip(have, want):
        for k in w:
            if h.get(k) != w[k]:
                diffs.append(f"step {w['step_seq']} {k}: {h.get(k)!r} != {w[k]!r}")
    return diffs


def utilisation(records: Sequence[StepRecord], tools: Sequence[Tool]) -> Dict[str, Dict[str, float]]:
    """Per equipment type: busy share of the scheduled horizon, mean/p95/max queue minutes."""
    if not records:
        return {}
    horizon = (max(r.end_time for r in records) - min(r.queue_entered_at for r in records)).total_seconds()
    type_of = {t.equipment_id: t.equipment_type for t in tools}
    n_tools: Dict[str, int] = {}
    for t in tools:
        n_tools[t.equipment_type] = n_tools.get(t.equipment_type, 0) + 1
    busy: Dict[str, float] = {}
    waits: Dict[str, List[float]] = {}
    for r in records:
        ty = type_of[r.equipment_id]
        busy[ty] = busy.get(ty, 0.0) + (r.end_time - r.start_time).total_seconds()
        waits.setdefault(ty, []).append((r.start_time - r.queue_entered_at).total_seconds() / 60)
    out = {}
    for ty, b in busy.items():
        w = sorted(waits[ty])
        out[ty] = {"utilisation": round(b / (horizon * n_tools[ty]), 4),
                   "queue_mean_min": round(sum(w) / len(w), 2),
                   "queue_p95_min": round(w[int(0.95 * (len(w) - 1))], 2),
                   "queue_max_min": round(w[-1], 2)}
    return out


def route_rows(steps: Sequence[RouteStep]) -> List[Mapping]:
    return [{"step_seq": s.step_seq, "step_code": s.step_code, "equipment_type": s.equipment_type,
             "nominal_minutes": s.nominal_minutes, "transfer_minutes": s.transfer_minutes,
             "nominal_parameters": dict(s.nominal_parameters)} for s in steps]
