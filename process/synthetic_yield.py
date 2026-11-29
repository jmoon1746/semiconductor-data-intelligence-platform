"""Synthetic yield impact layer, model ``lot_uniform`` (ADR-015). Real wafer_map / wafer_yield are read-only.

A cause = a sensor-v2 anomaly scenario (equipment, sensor, intensity over time) + the route step it affects
+ a design-assumption ``max_loss_rate``. A lot whose affected step ran on the cause tool while the intensity
was > 0 loses ``loss_rate = min(1, max_loss_rate × loss_scale × intensity(step_start))`` of each wafer's
pass dies (± deterministic jitter). Each cause is applied at most ONCE per lot (earliest qualifying step if the
step repeats in the route). Losses are capped so that total extra fails per wafer ≤ pass dies.

Mitigation scenarios add ``isolations``: from ``isolate_from`` on, the tool is assumed removed and later lots are
not affected (simplification: re-dispatch load is ignored — ADR-015 Trade-off).

Scenarios are immutable and store a complete input snapshot (snapshot_version 2) so they can be regenerated
even after the config file changes. Writing is fail-closed: leftover effect rows of an unpublished scenario
(failed earlier attempt) block a retry instead of being duplicated.

    python3 -m process.synthetic_yield apply        # all scenarios in process/scenarios/yield_v1.json
    python3 -m process.synthetic_yield verify       # regenerate + re-read persisted rows, compare hashes + bounds
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "streaming"))
from sensor_generator import Scenario, load_scenarios, parse_ts, stable_u64  # noqa: E402

GENERATOR_VERSION = "synthetic-yield-v1"
SNAPSHOT_VERSION = 2
SPEC_PATH = REPO_ROOT / "process" / "scenarios" / "yield_v1.json"
YIELD_DATASET_CODE = "synthetic_yield.v1"
KINDS = ("baseline", "anomaly", "mitigation", "sensitivity")
UTC = timezone.utc


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class Cause:
    cause_id: str
    equipment_code: str
    step_code: str
    max_loss_rate: float
    sensor: Scenario


@dataclass(frozen=True)
class Isolation:
    equipment_code: str
    isolate_from: datetime


@dataclass(frozen=True)
class ScenarioSpec:
    scenario_id: str
    kind: str
    causes: Tuple[Cause, ...]
    loss_scale: float = 1.0
    isolations: Tuple[Isolation, ...] = ()
    parent: str = ""
    notes: Dict = field(default_factory=dict, compare=False, hash=False)

    def to_json(self, seed: Optional[int] = None, jitter_rel: Optional[float] = None) -> Dict:
        out = {"scenario_id": self.scenario_id, "kind": self.kind, "parent": self.parent,
               "loss_scale": self.loss_scale,
               "causes": [{"cause_id": c.cause_id, "equipment_code": c.equipment_code, "step_code": c.step_code,
                           "max_loss_rate": c.max_loss_rate,
                           "window": [c.sensor.start_time.isoformat(), c.sensor.end_time.isoformat()],
                           "sensor": {"sensor_name": c.sensor.sensor_name, "anomaly_type": c.sensor.anomaly_type,
                                      "start_time": c.sensor.start_time.isoformat(),
                                      "ramp_hours": c.sensor.ramp_hours, "hold_hours": c.sensor.hold_hours,
                                      "recovery_hours": c.sensor.recovery_hours,
                                      "magnitude_rel": c.sensor.magnitude_rel}}
                          for c in self.causes],
               "isolations": [{"equipment_code": i.equipment_code, "isolate_from": i.isolate_from.isoformat()}
                              for i in self.isolations],
               "notes": self.notes}
        if seed is not None:
            out.update({"snapshot_version": SNAPSHOT_VERSION, "seed": seed, "jitter_rel": jitter_rel,
                        "effects_hash_version": EFFECTS_HASH_VERSION})
        return out


@dataclass(frozen=True)
class StepHit:
    lot_id: int
    lot_code: str
    step_seq: int
    step_code: str
    equipment_id: int
    equipment_code: str
    step_start: datetime


@dataclass(frozen=True)
class Wafer:
    lot_code: str
    wafer_index: int
    pass_dies: int


@dataclass(frozen=True)
class Effect:
    scenario_id: str
    lot_code: str
    wafer_index: int
    lot_id: int
    cause_id: str
    equipment_id: int
    step_seq: int
    step_code: str
    step_start: datetime
    window_start: datetime
    window_end: datetime
    intensity: float
    loss_rate: float
    pass_dies_before: int
    extra_fail_dies: int
    effect_model: str = "lot_uniform"


def jitter(seed: int, cause_id: str, lot_code: str, wafer_index: int, rel: float) -> float:
    """Deterministic value in [-rel, +rel). Independent of scenario → paired comparisons across scenarios."""
    u = stable_u64("yield-jitter", seed, cause_id, lot_code, wafer_index) / float(1 << 64)
    return (2.0 * u - 1.0) * rel


def compute_effects(spec: ScenarioSpec, hits: Sequence[StepHit], wafers: Dict[str, Sequence[Wafer]],
                    seed: int, jitter_rel: float = 0.2) -> List[Effect]:
    if spec.kind not in KINDS:
        raise ValueError(f"unknown scenario kind {spec.kind}")
    if spec.loss_scale < 0:
        raise ValueError("loss_scale must be >= 0")
    isolated = {i.equipment_code: i.isolate_from for i in spec.isolations}
    remaining: Dict[Tuple[str, int], int] = {}
    out: List[Effect] = []
    # earliest step first so a repeated step applies the cause once, at its first qualifying pass (review B R1-F2)
    ordered_hits = sorted(hits, key=lambda h: (h.lot_code, h.step_start, h.step_seq, h.equipment_code))
    for cause in sorted(spec.causes, key=lambda c: c.cause_id):
        applied_lots = set()
        for h in ordered_hits:
            if h.lot_code in applied_lots:
                continue
            if h.equipment_code != cause.equipment_code or h.step_code != cause.step_code:
                continue
            iso = isolated.get(h.equipment_code)
            if iso is not None and h.step_start >= iso:
                continue
            k = cause.sensor.intensity(h.step_start)
            if k <= 0:
                continue
            applied_lots.add(h.lot_code)
            rate = min(1.0, cause.max_loss_rate * spec.loss_scale * k)
            for w in sorted(wafers.get(h.lot_code, ()), key=lambda w: w.wafer_index):
                key = (w.lot_code, w.wafer_index)
                left = remaining.setdefault(key, w.pass_dies)
                factor = max(0.0, 1.0 + jitter(seed, cause.cause_id, w.lot_code, w.wafer_index, jitter_rel))
                extra = min(int(math.floor(w.pass_dies * rate * factor)), left)
                remaining[key] = left - extra
                out.append(Effect(spec.scenario_id, w.lot_code, w.wafer_index, h.lot_id, cause.cause_id,
                                  h.equipment_id, h.step_seq, h.step_code, h.step_start, cause.sensor.start_time,
                                  cause.sensor.end_time, round(k, 9), round(rate, 9), w.pass_dies, extra))
    return out


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


EFFECTS_HASH_VERSION = 2


def effects_hash(effects: Iterable[Effect], version: int = EFFECTS_HASH_VERSION) -> str:
    """v2 covers every persisted field (review B re-review R1-F2). v1 is kept only to check digests stored by
    scenarios written before v2; verify() additionally requires persisted == regenerated under v2."""
    if version not in (1, 2):
        raise ValueError(f"unknown effects hash version {version}")
    h = hashlib.sha256()
    for e in sorted(effects, key=lambda e: (e.lot_code, e.wafer_index, e.cause_id, e.step_seq)):
        line = (f"{e.scenario_id}|{e.lot_code}|{e.wafer_index}|{e.cause_id}|{e.equipment_id}|{e.step_seq}|"
                f"{int(_utc(e.step_start).timestamp())}|{e.loss_rate:.9f}|{e.pass_dies_before}|{e.extra_fail_dies}")
        if version == 2:
            line += (f"|{e.lot_id}|{e.step_code}|{int(_utc(e.window_start).timestamp())}|"
                     f"{int(_utc(e.window_end).timestamp())}|{e.intensity:.9f}|{e.effect_model}")
        h.update((line + "\n").encode())
    return h.hexdigest()


def check_bounds(effects: Sequence[Effect], wafers: Dict[str, Sequence[Wafer]]) -> List[str]:
    """Independent re-check: per-wafer total extra ≤ pass dies, non-negative, loss_rate in [0, 1],
    and at most one application per (cause, lot)."""
    passes = {(w.lot_code, w.wafer_index): w.pass_dies for ws in wafers.values() for w in ws}
    total: Dict[Tuple[str, int], int] = {}
    per_cause_wafer: Dict[Tuple[str, str, int], int] = {}
    errors = []
    for e in effects:
        if e.extra_fail_dies < 0 or not (0.0 <= e.loss_rate <= 1.0):
            errors.append(f"bad value {e}")
        total[(e.lot_code, e.wafer_index)] = total.get((e.lot_code, e.wafer_index), 0) + e.extra_fail_dies
        k = (e.cause_id, e.lot_code, e.wafer_index)
        per_cause_wafer[k] = per_cause_wafer.get(k, 0) + 1
    for k, v in total.items():
        if v > passes.get(k, -1):
            errors.append(f"wafer {k} extra {v} > pass {passes.get(k)}")
    errors.extend(f"cause applied {n}x to wafer {k}" for k, n in per_cause_wafer.items() if n > 1)
    return errors


# ---------------------------------------------------------------------------- spec loading / snapshots

def load_spec(path: Path = SPEC_PATH) -> Tuple[Dict, Dict[str, Cause], List[ScenarioSpec]]:
    raw = json.loads(path.read_text())
    sensor = {s.scenario_id: s for s in load_scenarios(REPO_ROOT / raw["sensor_scenarios"])}
    causes = {}
    for c in raw["causes"]:
        s = sensor[c["cause_id"]]
        causes[c["cause_id"]] = Cause(c["cause_id"], s.equipment_code, c["step_code"], float(c["max_loss_rate"]), s)
    specs = []
    for s in raw["scenarios"]:
        chosen = tuple(causes.values()) if s["causes"] == ["*"] else tuple(causes[c] for c in s["causes"])
        specs.append(ScenarioSpec(s["scenario_id"], s["kind"], chosen, float(s.get("loss_scale", 1.0)),
                                  tuple(Isolation(i["equipment_code"], parse_ts(i["isolate_from"]))
                                        for i in s.get("isolations", [])), s.get("parent", "")))
    return raw, causes, specs


def spec_from_json(d: Dict, causes: Dict[str, Cause], default_jitter: float) -> Tuple[ScenarioSpec, float]:
    """Rebuild a stored scenario. snapshot_version 2 → only the stored snapshot is used (review B R1-F4).
    Legacy snapshots (no sensor parameters) fall back to the config, but only after every recorded field
    (tool, step, max_loss_rate, window) is checked equal; otherwise SpecError."""
    if d.get("snapshot_version") == SNAPSHOT_VERSION:
        built = []
        for c in d["causes"]:
            s = c["sensor"]
            sc = Scenario(c["cause_id"], c["equipment_code"], s["sensor_name"], s["anomaly_type"],
                          parse_ts(s["start_time"]), float(s["ramp_hours"]), float(s["hold_hours"]),
                          float(s["recovery_hours"]), float(s["magnitude_rel"]))
            built.append(Cause(c["cause_id"], c["equipment_code"], c["step_code"], float(c["max_loss_rate"]), sc))
        jit = float(d["jitter_rel"])
    else:
        built = []
        for c in d["causes"]:
            cur = causes.get(c["cause_id"])
            if cur is None:
                raise SpecError(f"{d['scenario_id']}: cause {c['cause_id']} no longer in config")
            recorded = (c["equipment_code"], c["step_code"], float(c["max_loss_rate"]), list(c["window"]))
            now = (cur.equipment_code, cur.step_code, cur.max_loss_rate,
                   [cur.sensor.start_time.isoformat(), cur.sensor.end_time.isoformat()])
            if recorded != now:
                raise SpecError(f"{d['scenario_id']}: legacy snapshot differs from config for {c['cause_id']}: "
                                f"{recorded} != {now}")
            built.append(cur)
        jit = default_jitter
    spec = ScenarioSpec(d["scenario_id"], d["kind"], tuple(built), float(d["loss_scale"]),
                        tuple(Isolation(i["equipment_code"], parse_ts(i["isolate_from"])) for i in d["isolations"]),
                        d.get("parent", ""), d.get("notes", {}))
    return spec, jit


def rebuild_scenario(d: Dict, load_config) -> Tuple[ScenarioSpec, float]:
    """snapshot_version 2 rebuilds from the stored snapshot alone; only legacy snapshots call load_config()
    (which may raise — the caller reports that per scenario)."""
    if d.get("snapshot_version") == SNAPSHOT_VERSION:
        return spec_from_json(d, {}, 0.0)
    raw, causes, _ = load_config()
    return spec_from_json(d, causes, raw["jitter_rel"])


def check_dataset_link(route_dataset_id: int, sensor_params: Dict, sensor_scenarios: str,
                       causes: Iterable[Cause], scenarios_digest_now: str) -> List[str]:
    """The sensor dataset must be generated from this route dataset, from the same injected scenario DEFINITIONS
    (content digest, not just the file name), over a window covering every cause window (review B R1-F5 and
    re-review R1-F1)."""
    errors = []
    if sensor_params.get("route_dataset_id") != route_dataset_id:
        errors.append(f"sensor dataset route_dataset_id {sensor_params.get('route_dataset_id')} "
                      f"!= route dataset {route_dataset_id}")
    if sensor_params.get("scenarios") != sensor_scenarios:
        errors.append(f"sensor dataset scenarios {sensor_params.get('scenarios')!r} != {sensor_scenarios!r}")
    recorded = sensor_params.get("scenarios_sha256")
    if not recorded:
        errors.append("sensor dataset has no scenario definitions digest (run sensor_v2 record-scenario-digest)")
    elif recorded != scenarios_digest_now:
        errors.append("scenario definitions changed since the sensor dataset was generated")
    window = sensor_params.get("window") or []
    if len(window) != 2:
        errors.append("sensor dataset has no window")
    else:
        w0, w1 = parse_ts(window[0] + "T00:00:00Z"), parse_ts(window[1] + "T00:00:00Z")
        for c in causes:
            if c.sensor.start_time < w0 or c.sensor.end_time > w1:
                errors.append(f"cause {c.cause_id} window outside sensor dataset window {window}")
    return errors


# ---------------------------------------------------------------------------- DB I/O (local dev only)

def dataset_ids(raw: Dict, causes: Iterable[Cause]) -> Tuple[int, int]:
    from process.db import pg_connect
    conn = pg_connect(readonly=True)
    try:
        cur = conn.cursor()
        found = {}
        for code in (raw["route_dataset_code"], raw["sensor_dataset_code"]):
            cur.execute("SELECT dataset_id, status, parameters FROM synthetic_dataset WHERE dataset_code=%s "
                        "ORDER BY dataset_version DESC LIMIT 1", (code,))
            row = cur.fetchone()
            if not row or row[1] != "complete":
                raise SystemExit(f"dataset {code} missing or not complete: {row and row[:2]}")
            found[code] = row
    finally:
        conn.close()
    route_ds = found[raw["route_dataset_code"]][0]
    sensor_ds, _, sensor_params = found[raw["sensor_dataset_code"]]
    from sensor_v2 import scenario_definitions_digest
    errors = check_dataset_link(route_ds, sensor_params, raw["sensor_scenarios"], causes,
                                scenario_definitions_digest(REPO_ROOT / raw["sensor_scenarios"]))
    if errors:
        raise SystemExit(f"route/sensor dataset link invalid: {errors}")
    return route_ds, sensor_ds


def fetch_hits(route_dataset_id: int, causes: Iterable[Cause]) -> List[StepHit]:
    from process.db import pg_connect
    conn = pg_connect(readonly=True)
    hits: List[StepHit] = []
    try:
        cur = conn.cursor()
        for c in causes:
            cur.execute("""SELECT h.lot_id, l.lot_code, h.step_seq, rs.step_code, h.equipment_id, e.equipment_code,
                                  h.start_time
                           FROM lot_step_history h
                           JOIN lot l USING (lot_id)
                           JOIN equipment e ON e.equipment_id = h.equipment_id
                           JOIN route_step rs ON rs.route_id = h.route_id AND rs.step_seq = h.step_seq
                           WHERE h.dataset_id = %s AND e.equipment_code = %s AND rs.step_code = %s
                             AND h.start_time >= %s AND h.start_time < %s""",
                        (route_dataset_id, c.equipment_code, c.step_code, c.sensor.start_time, c.sensor.end_time))
            hits.extend(StepHit(r[0], r[1], r[2], r[3], r[4], r[5], r[6].astimezone(UTC)) for r in cur.fetchall())
    finally:
        conn.close()
    return sorted(set(hits), key=lambda h: (h.lot_code, h.step_seq))


def fetch_wafers(ch, lot_codes: Iterable[str]) -> Dict[str, List[Wafer]]:
    codes = sorted(set(lot_codes))
    out: Dict[str, List[Wafer]] = {}
    if not codes:
        return out
    rows = ch.query("SELECT lot_code, wafer_index, pass_dies FROM wafer_yield WHERE lot_code IN {c:Array(String)}",
                    parameters={"c": codes}).result_rows
    for lot_code, wi, p in rows:
        out.setdefault(lot_code, []).append(Wafer(lot_code, int(wi), int(p)))
    return out


def fetch_persisted_effects(ch, scenario_id: str) -> List[Effect]:
    rows = ch.query("""SELECT scenario_id, lot_code, wafer_index, lot_id, cause_id, equipment_id, step_seq, step_code,
                              step_start, effect_window_start, effect_window_end, intensity, loss_rate,
                              pass_dies_before, extra_fail_dies, effect_model
                       FROM synthetic_yield_effect WHERE scenario_id = {s:String}""",
                    parameters={"s": scenario_id}).result_rows
    return [Effect(r[0], r[1], int(r[2]), int(r[3]), r[4], int(r[5]), int(r[6]), r[7], _utc(r[8]), _utc(r[9]),
                   _utc(r[10]), float(r[11]), float(r[12]), int(r[13]), int(r[14]), str(r[15])) for r in rows]


def ensure_yield_dataset(raw: Dict, route_id_ds: int) -> int:
    from process.db import pg_connect
    conn = pg_connect(readonly=False)
    try:
        cur = conn.cursor()
        cur.execute("SELECT route_id FROM synthetic_dataset WHERE dataset_id=%s", (route_id_ds,))
        route_id = cur.fetchone()[0]
        cur.execute("INSERT INTO synthetic_dataset (dataset_code, dataset_version, kind, storage_location, generator, "
                    "generator_version, seed, route_id, parameters, status, notes) VALUES "
                    "(%s,1,'synthetic_yield','clickhouse.dip.synthetic_yield_effect','process/synthetic_yield.py',%s,"
                    "%s,%s,%s,'complete',%s) ON CONFLICT (dataset_code, dataset_version) DO NOTHING",
                    (YIELD_DATASET_CODE, GENERATOR_VERSION, raw["seed"], route_id,
                     json.dumps({k: raw[k] for k in ("effect_model", "jitter_rel", "causes", "sensor_scenarios")}),
                     "Designed (synthetic) causality on top of real WM-811K yield. Not real fab results (ADR-015)."))
        cur.execute("SELECT dataset_id FROM synthetic_dataset WHERE dataset_code=%s AND dataset_version=1",
                    (YIELD_DATASET_CODE,))
        ds = cur.fetchone()[0]
        conn.commit()
        return ds
    finally:
        conn.close()


def _count(ch, table: str, scenario_id: str) -> int:
    return ch.query(f"SELECT count() FROM {table} WHERE scenario_id = {{s:String}}",
                    parameters={"s": scenario_id}).result_rows[0][0]


def write_scenario(ch, spec: ScenarioSpec, effects: Sequence[Effect], ids: Tuple[int, int, int], seed: int,
                   jitter_rel: float) -> Dict:
    yield_ds, route_ds, sensor_ds = ids
    if _count(ch, "synthetic_yield_scenario", spec.scenario_id):
        raise SystemExit(f"scenario {spec.scenario_id} already exists — scenarios are immutable; use a new id")
    orphans = _count(ch, "synthetic_yield_effect", spec.scenario_id)
    if orphans:
        # A previous attempt wrote effects but not the scenario row. Appending again would double the losses
        # (review B R1-F1). Deleting them is a destructive step that needs the user's approval.
        raise SystemExit(f"scenario {spec.scenario_id}: {orphans} orphan effect rows from an earlier failed attempt; "
                         "remove them (user approval required) or use a new scenario id")
    digest = effects_hash(effects)
    if effects:
        cols = ["scenario_id", "lot_code", "wafer_index", "lot_id", "cause_id", "effect_model", "equipment_id",
                "step_seq", "step_code", "step_start", "effect_window_start", "effect_window_end", "intensity",
                "loss_rate", "pass_dies_before", "extra_fail_dies"]
        rows = [[e.scenario_id, e.lot_code, e.wafer_index, e.lot_id, e.cause_id, e.effect_model, e.equipment_id,
                 e.step_seq, e.step_code, e.step_start, e.window_start, e.window_end, e.intensity, e.loss_rate,
                 e.pass_dies_before, e.extra_fail_dies] for e in effects]
        ch.insert("synthetic_yield_effect", rows, column_names=cols)
    # Scenario row last: its presence marks the effects as complete.
    ch.insert("synthetic_yield_scenario",
              [[spec.scenario_id, spec.kind, spec.parent, yield_ds, route_ds, sensor_ds, seed, GENERATOR_VERSION,
                json.dumps(spec.to_json(seed, jitter_rel), ensure_ascii=False), len(effects), digest]],
              column_names=["scenario_id", "scenario_kind", "parent_scenario_id", "yield_dataset_id",
                            "route_dataset_id", "sensor_dataset_id", "seed", "generator_version", "spec_json",
                            "effect_rows", "content_hash"])
    return {"scenario_id": spec.scenario_id, "effect_rows": len(effects),
            "extra_fail_dies": sum(e.extra_fail_dies for e in effects),
            "affected_lots": len({e.lot_code for e in effects}), "content_hash": digest}


def run_scenarios(specs: Sequence[ScenarioSpec], raw: Optional[Dict] = None) -> List[Dict]:
    """Compute + validate + write. Used by `apply` and by the mitigation analysis (T6)."""
    from process.db import ch_client
    raw = raw or load_spec()[0]
    all_causes = list({c.cause_id: c for s in specs for c in s.causes}.values())
    route_ds, sensor_ds = dataset_ids(raw, all_causes)
    yield_ds = ensure_yield_dataset(raw, route_ds)
    hits = fetch_hits(route_ds, all_causes)
    ch = ch_client(readonly=False)
    wafers = fetch_wafers(ch, (h.lot_code for h in hits))
    results = []
    for spec in specs:
        effects = compute_effects(spec, hits, wafers, raw["seed"], raw["jitter_rel"])
        errors = check_bounds(effects, wafers)
        if errors:
            raise SystemExit(f"{spec.scenario_id}: bound check failed: {errors[:3]}")
        results.append(write_scenario(ch, spec, effects, (yield_ds, route_ds, sensor_ds), raw["seed"],
                                      raw["jitter_rel"]))
    return results


def verify() -> Dict:
    """For every stored scenario: regenerate from its own snapshot + stored seed, re-read the persisted rows, and
    require stored digest == regenerated == persisted (review B R1-F3/F4). Also orphan rows and view bounds."""
    from process.db import ch_client
    config_cache: Dict = {}

    def load_config():
        if "value" not in config_cache:
            config_cache["value"] = load_spec()
        return config_cache["value"]

    ch = ch_client(readonly=True)
    stored = ch.query("SELECT scenario_id, spec_json, content_hash, effect_rows, route_dataset_id, seed "
                      "FROM synthetic_yield_scenario ORDER BY scenario_id").result_rows
    out = {"scenarios": {}}
    for sid, spec_json, digest, n, route_ds, seed in stored:
        d = json.loads(spec_json)
        try:
            spec, jit = rebuild_scenario(d, load_config)
        except (SpecError, OSError, KeyError, ValueError) as exc:
            out["scenarios"][sid] = {"error": f"{type(exc).__name__}: {exc}", "ok": False}
            continue
        hits = fetch_hits(route_ds, spec.causes)
        wafers = fetch_wafers(ch, (h.lot_code for h in hits))
        regenerated = compute_effects(spec, hits, wafers, int(seed), jit)
        persisted = fetch_persisted_effects(ch, sid)
        stored_version = int(d.get("effects_hash_version", 1))      # digests written before v2 are v1
        r_hash, p_hash = effects_hash(regenerated, stored_version), effects_hash(persisted, stored_version)
        full_match = effects_hash(regenerated) == effects_hash(persisted)   # every field, always v2
        res = {"snapshot_version": d.get("snapshot_version", 1), "stored_hash_version": stored_version,
               "rows": n, "persisted_rows": len(persisted),
               "regenerated_hash_match": r_hash == digest, "persisted_hash_match": p_hash == digest,
               "persisted_equals_regenerated_all_fields": full_match,
               "bound_errors": len(check_bounds(persisted, wafers))}
        res["ok"] = (res["regenerated_hash_match"] and res["persisted_hash_match"] and full_match
                     and n == len(persisted) == len(regenerated) and res["bound_errors"] == 0)
        out["scenarios"][sid] = res
    orphans = ch.query("""SELECT count() FROM (SELECT DISTINCT scenario_id FROM synthetic_yield_effect)
                          WHERE scenario_id NOT IN (SELECT scenario_id FROM synthetic_yield_scenario)""").result_rows[0][0]
    bounds = ch.query("""SELECT countIf(scenario_pass_dies > real_pass_dies),
                                countIf(scenario_pass_dies + scenario_fail_dies != real_pass_dies + real_fail_dies),
                                countIf(synthetic_extra_fail > real_pass_dies)
                         FROM wafer_yield_scenario""").result_rows[0]
    excess = ch.query("""SELECT count() FROM (SELECT scenario_id, lot_code, wafer_index, sum(extra_fail_dies) s,
                                any(pass_dies_before) p FROM synthetic_yield_effect GROUP BY 1,2,3) WHERE s > p"""
                      ).result_rows[0][0]
    baseline_eq = ch.query("""SELECT countIf(scenario_pass_dies != real_pass_dies) FROM wafer_yield_scenario
                              WHERE scenario_kind = 'baseline'""").result_rows[0][0]
    out["orphan_effect_scenarios"] = orphans
    out["view_violations"] = {"pass_increased": bounds[0], "valid_dies_changed": bounds[1],
                              "extra_gt_pass": bounds[2], "raw_effect_sum_gt_pass": excess,
                              "baseline_differs_from_real": baseline_eq}
    out["ok"] = (all(v.get("ok") for v in out["scenarios"].values()) and orphans == 0
                 and not any(out["view_violations"].values()))
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=("apply", "verify"))
    a = p.parse_args(argv)
    if a.command == "apply":
        raw, _, specs = load_spec()
        out = run_scenarios(specs, raw)
        ok = True
    else:
        out = verify()
        ok = out["ok"]
    print(json.dumps(out, indent=2, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
