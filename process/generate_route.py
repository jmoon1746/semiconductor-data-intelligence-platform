"""Generate / verify the synthetic lot step history (ADR-014) and register v1 sensor data.

  python3 -m process.generate_route plan                 # schedule in memory, validate, print stats (no writes)
  python3 -m process.generate_route apply                # write route + lot_step_history (refuses if dataset exists)
  python3 -m process.generate_route verify               # regenerate, compare hash with DB rows, run DB views
  python3 -m process.generate_route register-v1          # register sensor v1 + its known data-quality gaps (idempotent)

Only new tables from migration 010 are written. lot / equipment / recipe are read-only.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from typing import Dict, List, Sequence, Tuple

from process.db import pg_connect
from process.route import (GENERATOR, GENERATOR_VERSION, HASH_VERSION, R_SYN_6, ROUTE_CODE, ROUTE_DESCRIPTION,
                           ROUTE_VERSION, LotRelease, RouteStep, StepRecord, Tool, records_hash, records_hash_legacy,
                           route_definition_diff, route_rows, schedule, utilisation, validate)

DEFAULT_SEED = 20250101
DATASET_CODE = f"lot_step_history.{ROUTE_CODE}"
DATASET_VERSION = 1


def fetch_inputs(conn) -> Tuple[List[Tool], List[LotRelease]]:
    cur = conn.cursor()
    cur.execute("SELECT equipment_id, equipment_code, equipment_type FROM equipment ORDER BY equipment_id")
    tools = [Tool(*row) for row in cur.fetchall()]
    cur.execute("SELECT lot_id, lot_code, recipe_id, start_time, equipment_id FROM lot ORDER BY lot_id")
    lots = [LotRelease(*row) for row in cur.fetchall()]
    return tools, lots


def build(seed: int, conn=None) -> Tuple[List[Tool], List[LotRelease], List[StepRecord]]:
    own = conn is None
    conn = conn or pg_connect(readonly=True)
    try:
        tools, lots = fetch_inputs(conn)
    finally:
        if own:
            conn.close()
    return tools, lots, schedule(lots, tools, R_SYN_6, seed)


def summary(tools, lots, records) -> Dict:
    v = validate(records, tools, R_SYN_6, lots)
    return {"lots": len(lots), "rows": len(records), "pinned_rows": sum(r.pinned_from_v1 for r in records),
            "first_queue": min(r.queue_entered_at for r in records).isoformat(),
            "last_end": max(r.end_time for r in records).isoformat(),
            "max_lot_cycle_minutes": max_cycle_minutes(records),
            "overlaps": len(v.overlaps), "order_violations": len(v.order_violations),
            "content_hash": records_hash(records), "by_type": utilisation(records, tools)}


def max_cycle_minutes(records: Sequence[StepRecord]) -> float:
    first: Dict[int, StepRecord] = {}
    last: Dict[int, StepRecord] = {}
    for r in records:
        if r.lot_id not in first or r.step_seq < first[r.lot_id].step_seq:
            first[r.lot_id] = r
        if r.lot_id not in last or r.step_seq > last[r.lot_id].step_seq:
            last[r.lot_id] = r
    return max((last[k].end_time - first[k].queue_entered_at).total_seconds() / 60 for k in first)


def ensure_route(cur, steps: Sequence[RouteStep]) -> int:
    """Insert the route if absent; if present it must match exactly (routes are immutable)."""
    cur.execute("SELECT route_id FROM process_route WHERE route_code=%s AND route_version=%s",
                (ROUTE_CODE, ROUTE_VERSION))
    row = cur.fetchone()
    want = route_rows(steps)
    if row is None:
        cur.execute("INSERT INTO process_route (route_code, route_version, description) VALUES (%s,%s,%s) "
                    "RETURNING route_id", (ROUTE_CODE, ROUTE_VERSION, ROUTE_DESCRIPTION))
        route_id = cur.fetchone()[0]
        for s in want:
            cur.execute("INSERT INTO route_step (route_id, step_seq, step_code, equipment_type, nominal_minutes, "
                        "transfer_minutes, nominal_parameters) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (route_id, s["step_seq"], s["step_code"], s["equipment_type"], s["nominal_minutes"],
                         s["transfer_minutes"], json.dumps(s["nominal_parameters"])))
        return route_id
    route_id = row[0]
    diffs = route_definition_diff(stored_route(cur, route_id), want)
    if diffs:
        raise SystemExit(f"{ROUTE_CODE} v{ROUTE_VERSION} exists with different steps {diffs[:3]} — "
                         "create a new route_version")
    return route_id


def stored_route(cur, route_id: int) -> List[Dict]:
    cur.execute("SELECT step_seq, step_code, equipment_type, nominal_minutes, transfer_minutes, nominal_parameters "
                "FROM route_step WHERE route_id=%s ORDER BY step_seq", (route_id,))
    return [dict(zip(("step_seq", "step_code", "equipment_type", "nominal_minutes", "transfer_minutes",
                      "nominal_parameters"), r)) for r in cur.fetchall()]


def apply(seed: int) -> Dict:
    conn = pg_connect(readonly=False)
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM synthetic_dataset WHERE dataset_code=%s AND dataset_version=%s",
                    (DATASET_CODE, DATASET_VERSION))
        if cur.fetchone():
            raise SystemExit(f"{DATASET_CODE} v{DATASET_VERSION} already exists — use verify, or bump the version")
        tools, lots, records = build(seed, conn)
        stats = summary(tools, lots, records)
        if stats["overlaps"] or stats["order_violations"]:
            raise SystemExit(f"in-memory validation failed: {stats}")
        route_id = ensure_route(cur, R_SYN_6)
        params = {"route": route_rows(R_SYN_6), "release": "lot.start_time (v1)", "dispatch": "FIFO by ready time",
                  "pin_rule": "step type == type of lot.equipment_id → that tool", "content_hash": stats["content_hash"],
                  "hash_version": HASH_VERSION}
        cur.execute("INSERT INTO synthetic_dataset (dataset_code, dataset_version, kind, storage_location, generator, "
                    "generator_version, seed, route_id, parameters, status, notes) VALUES "
                    "(%s,%s,'lot_step_history','postgres.lot_step_history',%s,%s,%s,%s,%s,'generating',%s) "
                    "RETURNING dataset_id",
                    (DATASET_CODE, DATASET_VERSION, GENERATOR, GENERATOR_VERSION, seed, route_id, json.dumps(params),
                     "Synthetic route history. Not real fab history (ADR-014)."))
        dataset_id = cur.fetchone()[0]
        buf = io.StringIO()
        for r in records:
            buf.write(f"{dataset_id}\t{r.lot_id}\t{r.step_seq}\t{route_id}\t{r.equipment_id}\t{r.recipe_id}\t"
                      f"{r.queue_entered_at.isoformat()}\t{r.start_time.isoformat()}\t{r.end_time.isoformat()}\t"
                      f"{'t' if r.pinned_from_v1 else 'f'}\n")
        buf.seek(0)
        cur.copy_from(buf, "lot_step_history", columns=("dataset_id", "lot_id", "step_seq", "route_id",
                                                        "equipment_id", "recipe_id", "queue_entered_at",
                                                        "start_time", "end_time", "pinned_from_v1"))
        cur.execute("SELECT (SELECT count(*) FROM v_lot_step_equipment_overlap WHERE dataset_id=%s), "
                    "(SELECT count(*) FROM v_lot_step_order_violation WHERE dataset_id=%s)", (dataset_id, dataset_id))
        db_overlap, db_order = cur.fetchone()
        if db_overlap or db_order:
            raise SystemExit(f"DB validation views not empty: overlap={db_overlap} order={db_order}; rolled back")
        cur.execute("UPDATE synthetic_dataset SET row_count=%s, status='complete' WHERE dataset_id=%s",
                    (len(records), dataset_id))
        conn.commit()
        stats.update({"dataset_id": dataset_id, "route_id": route_id, "db_overlap": db_overlap, "db_order": db_order})
        return stats
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def verify(seed: int) -> Dict:
    """Regenerate and compare with the DB (review A R1-F3/F4): full-precision hash, route identity and
    definition, every history row on the dataset's route, every lot covered, DB invariant views empty."""
    conn = pg_connect(readonly=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT dataset_id, seed, row_count, route_id, parameters FROM synthetic_dataset "
                    "WHERE dataset_code=%s AND dataset_version=%s", (DATASET_CODE, DATASET_VERSION))
        row = cur.fetchone()
        if not row:
            raise SystemExit("dataset not found")
        dataset_id, db_seed, row_count, route_id, params = row
        cur.execute("SELECT route_code, route_version FROM process_route WHERE route_id=%s", (route_id,))
        route_identity = cur.fetchone()
        route_diffs = route_definition_diff(stored_route(cur, route_id), route_rows(R_SYN_6))
        if params.get("route") != route_rows(R_SYN_6):
            route_diffs.append("registered parameters.route differs from R_SYN_6")
        tools, lots, records = build(db_seed, conn)
        cur.execute("SELECT lot_id, step_seq, equipment_id, recipe_id, queue_entered_at, start_time, end_time, "
                    "pinned_from_v1, route_id FROM lot_step_history WHERE dataset_id=%s", (dataset_id,))
        raw = cur.fetchall()
        db_records = [StepRecord(*r[:8]) for r in raw]
        foreign_route_rows = sum(1 for r in raw if r[8] != route_id)
        lots_covered = len({r[0] for r in raw})
        cur.execute("SELECT (SELECT count(*) FROM v_lot_step_equipment_overlap WHERE dataset_id=%s), "
                    "(SELECT count(*) FROM v_lot_step_order_violation WHERE dataset_id=%s)", (dataset_id, dataset_id))
        db_overlap, db_order = cur.fetchone()
    finally:
        conn.close()
    out = judge(params, route_identity, route_diffs, records, db_records, foreign_route_rows, lots_covered,
                len(lots), row_count, db_overlap, db_order)
    out.update({"dataset_id": dataset_id, "seed": db_seed})
    return out


def judge(params: Dict, route_identity, route_diffs: Sequence[str], records: Sequence[StepRecord],
          db_records: Sequence[StepRecord], foreign_route_rows: int, lots_covered: int, lots_expected: int,
          row_count: int, db_overlap: int, db_order: int) -> Dict:
    """Pure decision logic of verify() (unit-tested; review A re-review R1-F1)."""
    regen, db_hash = records_hash(records), records_hash(db_records)
    stored = params.get("content_hash")
    if params.get("hash_version") == HASH_VERSION:
        stored_ok = stored == regen
    else:  # written before hash v2: stored hash is whole-second; full precision is checked regen vs DB rows
        stored_ok = stored == records_hash_legacy(records)
    out = {"row_count": row_count, "db_rows": len(db_records),
           "route": route_identity, "route_definition_diffs": list(route_diffs),
           "foreign_route_rows": foreign_route_rows, "lots_covered": lots_covered, "lots_expected": lots_expected,
           "stored_hash_version": params.get("hash_version", 1), "stored_hash_match": stored_ok,
           "regenerated_hash": regen, "db_hash": db_hash, "db_overlap": db_overlap, "db_order_violations": db_order}
    out["deterministic"] = regen == db_hash and stored_ok
    out["ok"] = (out["deterministic"] and tuple(route_identity or ()) == (ROUTE_CODE, ROUTE_VERSION)
                 and not route_diffs and foreign_route_rows == 0 and lots_covered == lots_expected
                 and row_count == len(db_records) and db_overlap == 0 and db_order == 0)
    return out


V1_DATASET = {
    "dataset_code": "sensor_events.v1", "dataset_version": 1, "kind": "sensor_events",
    "storage_location": "clickhouse.dip.sensor_events", "generator": "streaming/sensor_generator.py",
    "generator_version": "sensor-gen-v3",
    "parameters": {"model": "single-equipment 120-min lots (ADR-010/011)", "route": None,
                   "interval_seconds": 60, "scenarios": "streaming/scenarios/phase3_2025_01.json (January only)",
                   "windows": ["2025-01-01..2025-02-01 backfill", "2025-02-01..2025-02-08 failure drills, no scenario"]},
    "notes": "Pre-route sensor data. Preserved unchanged; v2 is generated separately.",
}
V1_ISSUES = [
    {"issue_code": "DQ-SENSOR-V1-2025-02-04-PARTIAL", "category": "missing_data", "severity": "medium",
     "affected_start": "2025-02-04T00:00:00+00:00", "affected_end": "2025-02-05T00:00:00+00:00",
     "affected_rows": 68054,
     "description": "Broker-restart drill with the producer inside the broker container: producer died, "
                    "68,054 of 95,040 events were never sent (source-side loss). 26,986 arrived without duplicates; "
                    "only 6 of 21 tools have data that day.",
     "evidence": "docs/benchmark/2026-11-12-streaming-pipeline.md (drill 2a); docs/runbook.md",
     "resolution_status": "accepted_known_gap"},
    {"issue_code": "DQ-SENSOR-V1-2025-02-03-ABSENT", "category": "missing_data", "severity": "low",
     "affected_start": "2025-02-03T00:00:00+00:00", "affected_end": "2025-02-04T00:00:00+00:00",
     "affected_rows": 95040,
     "description": "No events for 2025-02-03 in v1. The drill script lists this date for the sink-restart drill, "
                    "but the drills actually used other dates; the reason no data exists was not recorded. "
                    "affected_rows assumes a full day equal to the other drill days (95,040 events).",
     "evidence": "sensor_events daily counts (37 distinct days, 2025-02-03 missing); scripts/streaming_failure_drill.sh",
     "resolution_status": "accepted_known_gap"},
]


def register_v1() -> Dict:
    conn = pg_connect(readonly=False)
    try:
        cur = conn.cursor()
        d = V1_DATASET
        cur.execute("INSERT INTO synthetic_dataset (dataset_code, dataset_version, kind, storage_location, generator, "
                    "generator_version, parameters, row_count, status, notes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,"
                    "'complete',%s) ON CONFLICT (dataset_code, dataset_version) DO NOTHING",
                    (d["dataset_code"], d["dataset_version"], d["kind"], d["storage_location"], d["generator"],
                     d["generator_version"], json.dumps(d["parameters"]), 3448426, d["notes"]))
        cur.execute("SELECT dataset_id FROM synthetic_dataset WHERE dataset_code=%s AND dataset_version=%s",
                    (d["dataset_code"], d["dataset_version"]))
        dataset_id = cur.fetchone()[0]
        for i in V1_ISSUES:
            cur.execute("INSERT INTO data_quality_issue (issue_code, dataset_id, category, severity, affected_start, "
                        "affected_end, affected_rows, description, evidence, resolution_status) VALUES "
                        "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (issue_code) DO NOTHING",
                        (i["issue_code"], dataset_id, i["category"], i["severity"], i["affected_start"],
                         i["affected_end"], i["affected_rows"], i["description"], i["evidence"],
                         i["resolution_status"]))
        conn.commit()
        cur.execute("SELECT issue_code, resolution_status FROM data_quality_issue WHERE dataset_id=%s ORDER BY 1",
                    (dataset_id,))
        return {"dataset_id": dataset_id, "issues": cur.fetchall()}
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("plan", "apply", "verify", "register-v1"))
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    a = p.parse_args(argv)
    if a.command == "plan":
        tools, lots, records = build(a.seed)
        out = summary(tools, lots, records)
    elif a.command == "apply":
        out = apply(a.seed)
    elif a.command == "verify":
        out = verify(a.seed)
    else:
        out = register_v1()
    print(json.dumps(out, indent=2, default=str))
    return 1 if a.command == "verify" and not out.get("ok") else 0


if __name__ == "__main__":
    sys.exit(main())
