"""Synthetic sensor v2 — events per Route step (ADR-014). v1 (sensor_generator.py / sensor_events) is untouched.

Differences from v1:
  - Source timeline is ``lot_step_history`` (a registered route dataset), not ``lot`` (single tool, 120 min).
  - Each step (10–15 min) has stabilization 2 min → processing → shutdown 2 min.
  - Events carry ``dataset_id`` and ``step_seq``; topic ``sensor-events-v2``; table ``sensor_events_v2``.
  - Registered in PostgreSQL ``synthetic_dataset`` as ``sensor_events.v2``.

    python3 streaming/sensor_v2.py generate --route-dataset 1 --start 2025-01-01 --end 2025-02-01 \
        --scenarios streaming/scenarios/v2_route_2025_01.json --sink kafka
    python3 streaming/sensor_v2.py check --mark-complete

Tests (no DB): python3 -B -m unittest discover -s streaming -p "test_sensor_v2.py"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

STREAMING_DIR = Path(__file__).resolve().parent
REPO_ROOT = STREAMING_DIR.parent
sys.path.insert(0, str(STREAMING_DIR))
sys.path.insert(0, str(REPO_ROOT))

from sensor_generator import (KEY_SEPARATOR, FileSink, KafkaConsoleSink, Scenario, SensorSpec,  # noqa: E402
                              SinkError, build_sensor_specs, derive_tau_minutes, exp_approach, format_ts,
                              load_scenarios, parse_ts, stable_u64)

GENERATOR_VERSION = "sensor-gen-v2-route-1"
DATASET_CODE = "sensor_events.v2"
TOPIC = "sensor-events-v2"
CONSUMER_GROUP = "clickhouse-sensor-v2-sink"
STAB_MINUTES = 2
SHUTDOWN_MINUTES = 2
GROUND_TRUTH_DIR = REPO_ROOT / "analysis" / "sensor_scenarios"


@dataclass(frozen=True)
class Equipment:
    equipment_id: int
    equipment_code: str
    equipment_type: str
    sensors: Tuple[SensorSpec, ...]


@dataclass(frozen=True)
class Step:
    lot_id: int
    lot_code: str
    step_seq: int
    equipment_id: int
    start_time: datetime
    end_time: datetime


@dataclass(frozen=True)
class Event:
    event_id: int
    event_time: datetime
    equipment_id: int
    equipment_code: str
    lot_id: int
    step_seq: int
    sensor_name: str
    process_state: str
    value: float
    scenario_id: Optional[str] = None


def baseline_at(t_rel_s: float, spec: SensorSpec, step_minutes: float) -> Tuple[float, str]:
    """Same convergence rule as v1, rescaled to a short step: stab 2 min, shutdown 2 min."""
    stab_end = STAB_MINUTES * 60.0
    proc_end = (step_minutes - SHUTDOWN_MINUTES) * 60.0
    stab_tau = derive_tau_minutes(spec.idle, spec.target, STAB_MINUTES)
    if t_rel_s < stab_end:
        return exp_approach(t_rel_s, spec.idle, spec.target, stab_tau), "stabilization"
    if t_rel_s < proc_end:
        return exp_approach(t_rel_s, spec.idle, spec.target, stab_tau), "processing"
    v0 = exp_approach(proc_end, spec.idle, spec.target, stab_tau)
    return exp_approach(t_rel_s - proc_end, v0, spec.idle, SHUTDOWN_MINUTES / 3.0), "shutdown"


def step_events(step: Step, eq: Equipment, interval_s: int, dataset_version: int,
                scenarios: Sequence[Scenario] = ()) -> List[Event]:
    """All events of one step. Independent of other steps → order/batch independent (deterministic)."""
    minutes = (step.end_time - step.start_time).total_seconds() / 60.0
    if minutes <= STAB_MINUTES + SHUTDOWN_MINUTES:
        raise ValueError(f"step too short for state model: lot {step.lot_id} step {step.step_seq}")
    n = int(minutes * 60) // interval_s
    out: List[Event] = []
    for spec in eq.sensors:
        rng = random.Random(stable_u64("noise-v2", dataset_version, eq.equipment_code, spec.name,
                                       step.lot_code, step.step_seq))
        sigma = spec.rel_noise * abs(spec.target)
        relevant = [s for s in scenarios if s.equipment_code == eq.equipment_code and s.sensor_name == spec.name]
        ar, scale = 0.0, math.sqrt(1.0 - spec.phi ** 2)
        for i in range(n):
            t = step.start_time + timedelta(seconds=i * interval_s)
            base, state = baseline_at(i * interval_s, spec, minutes)
            ar = spec.phi * ar + scale * rng.gauss(0.0, 1.0)
            mult, shift, sid = 1.0, 0.0, None
            for s in relevant:
                k = s.intensity(t)
                if k <= 0:
                    continue
                sid = s.scenario_id
                if s.anomaly_type == "variance_increase":
                    mult *= 1.0 + (s.magnitude_rel - 1.0) * k
                else:
                    shift += s.magnitude_rel * spec.target * k
            out.append(Event(stable_u64("event-v2", dataset_version, eq.equipment_code, spec.name, t.isoformat()),
                             t, eq.equipment_id, eq.equipment_code, step.lot_id, step.step_seq, spec.name, state,
                             max(base + shift + ar * sigma * mult, spec.clamp_min), sid))
    return out


def to_message(ev: Event, dataset_id: int, produced_at: datetime) -> str:
    payload = {"event_id": ev.event_id, "event_time": format_ts(ev.event_time), "dataset_id": dataset_id,
               "equipment_id": ev.equipment_id, "lot_id": ev.lot_id, "step_seq": ev.step_seq,
               "sensor_name": ev.sensor_name, "process_state": ev.process_state, "value": round(ev.value, 9),
               "produced_at": format_ts(produced_at)}
    return ev.equipment_code + KEY_SEPARATOR + json.dumps(payload, separators=(",", ":")) + "\n"


@dataclass
class RunStats:
    steps: int = 0
    events: int = 0
    id_sum: int = 0                    # sum(event_id) mod 2^64 — compared with ClickHouse sum()
    value_sum: float = 0.0             # sum of the rounded values actually sent
    scenario_events: Dict[str, int] = field(default_factory=dict)
    scenario_steps: Dict[str, List[Tuple[int, int]]] = field(default_factory=dict)


def generate(equipment: Dict[int, Equipment], steps: Iterable[Step], interval_s: int, dataset_id: int,
             dataset_version: int, scenarios: Sequence[Scenario], sink) -> RunStats:
    st = RunStats()
    for step in steps:
        st.steps += 1
        for ev in step_events(step, equipment[step.equipment_id], interval_s, dataset_version, scenarios):
            try:
                sink.write(to_message(ev, dataset_id, datetime.now(timezone.utc)))
            except SinkError as exc:
                exc.events_written = st.events
                raise
            st.events += 1
            st.id_sum = (st.id_sum + ev.event_id) % (1 << 64)
            st.value_sum += round(ev.value, 9)
            if ev.scenario_id:
                st.scenario_events[ev.scenario_id] = st.scenario_events.get(ev.scenario_id, 0) + 1
                hit = st.scenario_steps.setdefault(ev.scenario_id, [])
                key = (step.lot_id, step.step_seq)
                if not hit or hit[-1] != key:
                    hit.append(key)
    return st


# ---------------------------------------------------------------------------- DB (local dev only)

def fetch(route_dataset_id: int, start: datetime, end: datetime) -> Tuple[Dict[int, Equipment], List[Step]]:
    from process.db import pg_connect
    conn = pg_connect(readonly=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT kind, status FROM synthetic_dataset WHERE dataset_id=%s", (route_dataset_id,))
        row = cur.fetchone()
        if row != ("lot_step_history", "complete"):
            raise SystemExit(f"route dataset {route_dataset_id} is not a complete lot_step_history dataset: {row}")
        cur.execute("SELECT equipment_id, equipment_code, equipment_type FROM equipment ORDER BY equipment_id")
        eq_rows = cur.fetchall()
        cur.execute("""SELECT equipment_id, config_key, config_value FROM equipment_configuration
                       WHERE effective_from <= %s AND (effective_to IS NULL OR effective_to > %s)""", (start, start))
        cfg: Dict[int, Dict[str, str]] = {}
        for eid, k, v in cur.fetchall():
            cfg.setdefault(eid, {})[k] = v
        cur.execute("""SELECT h.lot_id, l.lot_code, h.step_seq, h.equipment_id, h.start_time, h.end_time
                       FROM lot_step_history h JOIN lot l USING (lot_id)
                       WHERE h.dataset_id = %s AND h.start_time >= %s AND h.start_time < %s
                       ORDER BY h.equipment_id, h.start_time""", (route_dataset_id, start, end))
        steps = [Step(r[0], r[1], r[2], r[3], r[4].astimezone(timezone.utc), r[5].astimezone(timezone.utc))
                 for r in cur.fetchall()]
    finally:
        conn.close()
    equipment = {eid: Equipment(eid, code, ty, tuple(build_sensor_specs(ty, cfg.get(eid, {}))))
                 for eid, code, ty in eq_rows}
    return equipment, steps


def register(version: int, route_dataset_id: int, params: Dict) -> int:
    from process.db import pg_connect
    conn = pg_connect(readonly=False)
    try:
        cur = conn.cursor()
        cur.execute("SELECT route_id FROM synthetic_dataset WHERE dataset_id=%s", (route_dataset_id,))
        route_id = cur.fetchone()[0]
        cur.execute("INSERT INTO synthetic_dataset (dataset_code, dataset_version, kind, storage_location, generator, "
                    "generator_version, seed, route_id, parameters, status, notes) VALUES "
                    "(%s,%s,'sensor_events','clickhouse.dip.sensor_events_v2','streaming/sensor_v2.py',%s,NULL,%s,%s,"
                    "'generating',%s) RETURNING dataset_id",
                    (DATASET_CODE, version, GENERATOR_VERSION, route_id, json.dumps(params),
                     "Route-step sensor data (ADR-014). v1 sensor_events preserved separately."))
        dataset_id = cur.fetchone()[0]
        conn.commit()
        return dataset_id
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_registry(dataset_id: int, **fields) -> None:
    from process.db import pg_connect
    conn = pg_connect(readonly=False)
    try:
        cur = conn.cursor()
        if "parameters_patch" in fields:
            cur.execute("UPDATE synthetic_dataset SET parameters = parameters || %s::jsonb WHERE dataset_id=%s",
                        (json.dumps(fields.pop("parameters_patch")), dataset_id))
        for k, v in fields.items():
            assert k in ("status", "row_count")
            cur.execute(f"UPDATE synthetic_dataset SET {k}=%s WHERE dataset_id=%s", (v, dataset_id))
        conn.commit()
    finally:
        conn.close()


def kafka_lag() -> Optional[Dict[str, int]]:
    out = subprocess.run(["docker", "exec", "dip-kafka", "/opt/kafka/bin/kafka-consumer-groups.sh",
                          "--bootstrap-server", "localhost:9092", "--describe", "--group", CONSUMER_GROUP],
                         capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        return None
    lags = {}
    for line in out.stdout.splitlines():
        cols = line.split()
        if len(cols) >= 6 and cols[1] == TOPIC and cols[2].isdigit():
            lags[f"p{cols[2]}"] = int(cols[5]) if cols[5].isdigit() else -1
    return lags


def v1_status(baseline: Optional[Path], current: Tuple) -> Tuple[Optional[bool], str]:
    """v1 preservation is mandatory (review B R1-F6): a missing or unreadable baseline is NOT a pass.
    Returns (True, 'match') | (False, 'mismatch: ...') | (None, reason the check could not run)."""
    if baseline is None:
        return None, "no --v1-baseline given (take one before generating)"
    try:
        stored = baseline.read_text().split()
    except OSError as exc:
        return None, f"baseline unreadable: {type(exc).__name__}"
    now = [str(x) for x in current]
    if len(stored) != 3:
        return None, "baseline malformed (expected '<count> <uniq> <checksum>')"
    return (True, "match") if stored == now else (False, f"mismatch: baseline {stored} != now {now}")


_DEF_KEYS = ("scenario_id", "equipment_code", "sensor_name", "anomaly_type", "start_time", "ramp_hours",
             "hold_hours", "recovery_hours", "magnitude_rel")


def scenario_definitions_digest(path: Path) -> str:
    """Content digest of the injected scenario DEFINITIONS (not the file name/formatting) — what a downstream
    dataset must match (review B re-review R1-F1)."""
    defs = []
    for s in load_scenarios(Path(path)):
        defs.append([s.scenario_id, s.equipment_code, s.sensor_name, s.anomaly_type, s.start_time.isoformat(),
                     repr(float(s.ramp_hours)), repr(float(s.hold_hours)), repr(float(s.recovery_hours)),
                     repr(float(s.magnitude_rel))])
    blob = json.dumps(sorted(defs), separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def generation_status(status: str, gen: Dict) -> Tuple[bool, str]:
    """A dataset may be completed only from a successful generation (review B re-review R1-F3)."""
    if status == "failed":
        return False, "registry status is 'failed'"
    if gen.get("success") is False:
        return False, "generation recorded as unsuccessful"
    if not gen or int(gen.get("events") or 0) <= 0:
        return False, "no successful generation recorded (0 events)"
    return True, "ok"


def record_scenario_digest(dataset_version: int) -> Dict:
    """Backfill for datasets generated before the digest existed: only after the scenario file's current
    definitions are shown equal to the ground truth written at generation time."""
    from process.db import pg_connect
    conn = pg_connect(readonly=False)
    try:
        cur = conn.cursor()
        cur.execute("SELECT dataset_id, parameters FROM synthetic_dataset WHERE dataset_code=%s AND dataset_version=%s",
                    (DATASET_CODE, dataset_version))
        row = cur.fetchone()
        if not row:
            raise SystemExit("v2 dataset not registered")
        dataset_id, params = row
        if params.get("scenarios_sha256"):
            return {"dataset_id": dataset_id, "status": "already recorded", "digest": params["scenarios_sha256"]}
        path = REPO_ROOT / params["scenarios"]
        data = json.loads(path.read_text())
        gt = json.loads((GROUND_TRUTH_DIR / f"{data['scenario_set']}_ground_truth.json").read_text())
        if gt.get("sensor_dataset_id") != dataset_id:
            raise SystemExit("ground truth belongs to another dataset")
        now = {s.scenario_id: [s.equipment_code, s.sensor_name, s.anomaly_type, s.start_time.isoformat(),
                               s.ramp_end.isoformat(), s.hold_end.isoformat(), s.end_time.isoformat(),
                               float(s.magnitude_rel)] for s in load_scenarios(path)}
        then = {g["scenario_id"]: [g["equipment_code"], g["sensor_name"], g["anomaly_type"], g["start_time"],
                                   g["ramp_end"], g["hold_end"], g["end_time"], float(g["magnitude_rel"])]
                for g in gt["scenarios"]}
        if now != then:
            raise SystemExit("scenario file no longer matches the definitions used at generation — not recording")
        digest = scenario_definitions_digest(path)
        cur.execute("UPDATE synthetic_dataset SET parameters = parameters || %s::jsonb WHERE dataset_id=%s",
                    (json.dumps({"scenarios_sha256": digest,
                                 "scenarios_sha256_note": "backfilled after matching the generation-time ground truth"}),
                     dataset_id))
        conn.commit()
        return {"dataset_id": dataset_id, "status": "recorded", "digest": digest}
    finally:
        conn.close()


def check(dataset_version: int, v1_baseline: Optional[Path], mark_complete: bool) -> Dict:
    from process.db import ch_client, pg_connect
    conn = pg_connect(readonly=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT dataset_id, parameters, status FROM synthetic_dataset "
                    "WHERE dataset_code=%s AND dataset_version=%s", (DATASET_CODE, dataset_version))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise SystemExit("v2 dataset not registered")
    dataset_id, params, status = row
    ch = ch_client(readonly=True)
    r = ch.query("SELECT count(), uniqExact(event_id), sum(event_id), sum(value), min(event_time), max(event_time), "
                 "uniqExact(equipment_id), uniqExact(lot_id, step_seq) FROM sensor_events_v2 WHERE dataset_id = {d:UInt32}",
                 parameters={"d": dataset_id}).result_rows[0]
    dlq = ch.query("SELECT count() FROM sensor_events_v2_dlq").result_rows[0][0]
    hourly = ch.query("SELECT sum(n) FROM sensor_hourly_stats_v2 WHERE dataset_id = {d:UInt32}",
                      parameters={"d": dataset_id}).result_rows[0][0]
    v1 = ch.query("SELECT count(), uniqExact(event_id), sum(cityHash64(event_id, value)) FROM sensor_events").result_rows[0]
    gen = params.get("generated", {})
    out = {"dataset_id": dataset_id, "rows": r[0], "unique_ids": r[1], "duplicates": r[0] - r[1],
           "expected_events": gen.get("events"), "id_sum_match": gen.get("id_sum") == int(r[2]),
           "value_sum_abs_diff": abs(gen.get("value_sum", float("nan")) - r[3]),
           "first_event": str(r[4]), "last_event": str(r[5]), "equipment": r[6], "steps": r[7],
           "expected_steps": gen.get("steps"), "hourly_stats_n": int(hourly or 0), "dlq_rows": dlq,
           "kafka_lag": kafka_lag(), "v1": {"rows": v1[0], "unique_ids": v1[1], "checksum": str(v1[2])}}
    out["v1_untouched"], out["v1_check"] = v1_status(v1_baseline, (v1[0], v1[1], v1[2]))
    out["generation_ok"], out["generation_check"] = generation_status(status, gen)
    tol = 1e-6 * max(1.0, abs(gen.get("value_sum", 0.0)))
    out["ok"] = (out["generation_ok"] and r[0] == gen.get("events") and r[0] == r[1] and out["id_sum_match"]
                 and out["value_sum_abs_diff"] <= tol and r[7] == gen.get("steps") and int(hourly or 0) == r[0]
                 and dlq == 0 and out["v1_untouched"] is True)
    if mark_complete and out["ok"]:
        update_registry(dataset_id, status="complete", row_count=r[0])
        out["registry"] = "complete"
    return out


def write_ground_truth(scenario_file: Path, scenarios: Sequence[Scenario], st: RunStats, dataset_id: int,
                       route_dataset_id: int, start: datetime, end: datetime) -> Path:
    data = json.loads(scenario_file.read_text())
    out = {"scenario_set": data["scenario_set"], "generator_version": GENERATOR_VERSION, "synthetic": True,
           "sensor_dataset_id": dataset_id, "route_dataset_id": route_dataset_id,
           "window": {"start": start.isoformat(), "end": end.isoformat()},
           "scenarios": [{"scenario_id": s.scenario_id, "equipment_code": s.equipment_code,
                          "sensor_name": s.sensor_name, "anomaly_type": s.anomaly_type,
                          "start_time": s.start_time.isoformat(), "ramp_end": s.ramp_end.isoformat(),
                          "hold_end": s.hold_end.isoformat(), "end_time": s.end_time.isoformat(),
                          "magnitude_rel": s.magnitude_rel,
                          "affected_events": st.scenario_events.get(s.scenario_id, 0),
                          "affected_steps": [list(k) for k in st.scenario_steps.get(s.scenario_id, [])]}
                         for s in scenarios]}
    GROUND_TRUTH_DIR.mkdir(parents=True, exist_ok=True)
    path = GROUND_TRUTH_DIR / f"{data['scenario_set']}_ground_truth.json"
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--route-dataset", type=int, required=True)
    g.add_argument("--start", required=True)
    g.add_argument("--end", required=True)
    g.add_argument("--interval", type=int, default=60)
    g.add_argument("--scenarios", type=Path, default=None)
    g.add_argument("--dataset-version", type=int, default=1)
    g.add_argument("--sink", choices=("kafka", "file"), default="kafka")
    g.add_argument("--out", type=Path, default=None)
    c = sub.add_parser("check")
    c.add_argument("--dataset-version", type=int, default=1)
    c.add_argument("--v1-baseline", type=Path, default=None, help="file: '<count> <uniq> <checksum>' taken before")
    c.add_argument("--mark-complete", action="store_true")
    d = sub.add_parser("record-scenario-digest", help="backfill the scenario definitions digest (verified first)")
    d.add_argument("--dataset-version", type=int, default=1)
    a = p.parse_args(argv)

    if a.cmd == "record-scenario-digest":
        print(json.dumps(record_scenario_digest(a.dataset_version), indent=2))
        return 0

    if a.cmd == "check":
        res = check(a.dataset_version, a.v1_baseline, a.mark_complete)
        print(json.dumps(res, indent=2, default=str))
        return 0 if res["ok"] else 1

    start, end = parse_ts(a.start + "T00:00:00Z"), parse_ts(a.end + "T00:00:00Z")
    scenarios = load_scenarios(a.scenarios)
    equipment, steps = fetch(a.route_dataset, start, end)
    for s in scenarios:
        eq = next((e for e in equipment.values() if e.equipment_code == s.equipment_code), None)
        if eq is None or s.sensor_name not in {sp.name for sp in eq.sensors}:
            p.error(f"scenario {s.scenario_id}: {s.equipment_code}/{s.sensor_name} does not exist")
    params = {"route_dataset_id": a.route_dataset, "window": [a.start, a.end], "interval_seconds": a.interval,
              "state_model": {"stabilization_min": STAB_MINUTES, "shutdown_min": SHUTDOWN_MINUTES},
              "scenarios": str(a.scenarios) if a.scenarios else None, "topic": TOPIC,
              "scenarios_sha256": scenario_definitions_digest(a.scenarios) if a.scenarios else None}
    if a.sink == "kafka":
        dataset_id = register(a.dataset_version, a.route_dataset, params)
        sink = KafkaConsoleSink(topic=TOPIC)
    else:
        dataset_id, sink = 0, FileSink(a.out or Path("sensor_events_v2.jsonl"))
    t0 = time.perf_counter()
    failed = False
    st = RunStats()
    try:
        st = generate(equipment, steps, a.interval, dataset_id, a.dataset_version, scenarios, sink)
    except SinkError as exc:
        failed = True
        print(json.dumps({"sink_error": str(exc), "events_written_before_failure": exc.events_written}),
              file=sys.stderr)
    rc = sink.close()
    summary = {"dataset_id": dataset_id, "steps": st.steps, "events": st.events, "id_sum": st.id_sum,
               "value_sum": st.value_sum, "seconds": round(time.perf_counter() - t0, 2), "sink_exit_code": rc,
               "sink_failed": failed, "scenario_events": st.scenario_events}
    if a.sink == "kafka":
        generated = {k: summary[k] for k in ("steps", "events", "id_sum", "value_sum", "scenario_events")}
        generated["success"] = not failed and rc == 0
        update_registry(dataset_id, status="failed" if (failed or rc) else "generating",
                        parameters_patch={"generated": generated})
        if a.scenarios and not failed and rc == 0:
            summary["ground_truth"] = str(write_ground_truth(a.scenarios, scenarios, st, dataset_id,
                                                             a.route_dataset, start, end))
    print(json.dumps(summary, indent=2))
    return 0 if rc == 0 and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
