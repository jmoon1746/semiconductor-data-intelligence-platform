"""Phase 5b — Route flow, sensor v2 detection, synthetic yield scenarios, candidate causes, mitigation hypotheses.

Sections are kept separate on purpose (ADR-015 결정 6):
  A. Synthetic route flow (ADR-014)                — simulation assumptions, not fab operations data
  B. Real WM-811K yield, per-step comparison         — statistical observation on real yield (no designed cause)
  C. Synthetic scenarios (baseline/anomaly/x0.5/x2)  — designed causality; NOT real fab yield improvement
  D. Candidate causes without ground truth           — evaluated against ground truth only afterwards
  E. Mitigation hypothesis (isolate after detection) — synthetic what-if; effect AND limits

    python3 analytics/route_scenario_analysis.py          # writes analysis/phase5b_*.csv + phase5b_route_synthetic_yield.md
"""
from __future__ import annotations

import csv
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ANALYTICS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYTICS_DIR.parent
sys.path.insert(0, str(ANALYTICS_DIR))
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "streaming"))

from sensor_analysis import MIN_FLAGGED_HOURS, AnomalyWindow, evaluate, flag_kind, group_windows  # noqa: E402
from yield_analysis import ANALYSIS_DIR, get_readonly_client  # noqa: E402

UTC = timezone.utc
JAN = (datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 2, 1, tzinfo=UTC))
SENSOR_DATASET_CODE = "sensor_events.v2"
ROUTE_DATASET_CODE = "lot_step_history.R-SYN-6"
GROUND_TRUTH = ANALYSIS_DIR / "sensor_scenarios" / "v2_route_2025_01_ground_truth.json"
CANDIDATE_DROP_PP = -2.0          # tool vs same-step fleet, same day
CANDIDATE_MIN_LOTS = 5
MITIGATION_DELAYS_H = (0, 4, 12, 24)
MITIGATION_PREFIX = "Y1_mit2_d"
# First mitigation run (2026-11-12) isolated at window start + 3h on a ROWS-168 baseline: CMP-03 was isolated 1h
# before its alert could be confirmed (review C R1-F1/F3). Kept as immutable history, excluded from comparisons.
SUPERSEDED_SCENARIOS = frozenset({"Y1_mit_d0", "Y1_mit_d4", "Y1_mit_d12", "Y1_mit_d24"})
DISCLAIMER = ("Synthetic 시나리오 — 실제 FAB 성과 아님. Route·공정 이력·센서·수율 손실은 설계된 가정이며, "
              "실제 WM-811K Yield는 변경하지 않았다.")


# ---------------------------------------------------------------------------- pure functions (tested)

@dataclass(frozen=True)
class LotStep:
    lot_code: str
    step_code: str
    equipment_code: str
    day: str


def per_step_tool_day(lot_steps: Sequence[LotStep], lot_yield: Dict[str, Tuple[int, int]]) -> List[Dict]:
    """For each (step, day): every tool's lot-mean yield vs the mean of the OTHER tools of that step that day.

    lot_yield[lot_code] = (pass, valid) → lot yield = pass / valid. Lots without yield are skipped.
    """
    cells: Dict[Tuple[str, str, str], List[float]] = {}
    for s in lot_steps:
        py = lot_yield.get(s.lot_code)
        if not py or py[1] <= 0:
            continue
        cells.setdefault((s.step_code, s.day, s.equipment_code), []).append(py[0] / py[1])
    by_step_day: Dict[Tuple[str, str], Dict[str, List[float]]] = {}
    for (step, day, eq), ys in cells.items():
        by_step_day.setdefault((step, day), {})[eq] = ys
    out = []
    for (step, day), tools in sorted(by_step_day.items()):
        for eq, ys in sorted(tools.items()):
            others = [y for e, v in tools.items() if e != eq for y in v]
            if not others:
                continue
            m, o = sum(ys) / len(ys), sum(others) / len(others)
            out.append({"step_code": step, "day": day, "equipment_code": eq, "lots": len(ys),
                        "tool_yield_pct": round(100 * m, 3), "fleet_yield_pct": round(100 * o, 3),
                        "diff_pp": round(100 * (m - o), 3)})
    return out


def flag_candidates(cells: Sequence[Dict], drop_pp: float = CANDIDATE_DROP_PP,
                    min_lots: int = CANDIDATE_MIN_LOTS) -> List[Dict]:
    return [c for c in cells if c["diff_pp"] <= drop_pp and c["lots"] >= min_lots]


def attach_sensor_evidence(flags: Sequence[Dict], windows: Sequence[AnomalyWindow]) -> List[Dict]:
    """Confidence by evidence, not by model opinion: sensor window on the same tool overlapping that day → high."""
    out = []
    for f in flags:
        d0 = datetime.fromisoformat(f["day"]).replace(tzinfo=UTC)
        d1 = d0 + timedelta(days=1)
        ws = [w for w in windows if w.equipment_code == f["equipment_code"] and w.start < d1 and w.end > d0]
        out.append({**f, "sensor_windows": ";".join(f"{w.sensor_name}:{w.kind}" for w in ws),
                    "confidence": "high" if ws else "medium"})
    return out


def truth_cells(truth: Sequence[Dict], causes: Dict[str, str]) -> set:
    """(step_code, equipment_code, day) for every day touched by a cause window. causes: cause_id → step_code."""
    out = set()
    for t in truth:
        if t["scenario_id"] not in causes:
            continue
        s = datetime.fromisoformat(t["start_time"])
        e = datetime.fromisoformat(t["end_time"])
        d = s.replace(hour=0, minute=0, second=0, microsecond=0)
        while d < e:
            out.add((causes[t["scenario_id"]], t["equipment_code"], d.date().isoformat()))
            d += timedelta(days=1)
    return out


def score_candidates(flags: Sequence[Dict], truth: set) -> Dict:
    got = {(f["step_code"], f["equipment_code"], f["day"]) for f in flags}
    tp = len(got & truth)
    return {"flagged": len(got), "true_positive": tp, "false_positive": len(got - truth),
            "truth_cells": len(truth), "recall": round(tp / len(truth), 3) if truth else None,
            "precision": round(tp / len(got), 3) if got else None}


def confirmed_alerts(rows: Sequence[Dict], windows: Sequence[AnomalyWindow]) -> List[Tuple[AnomalyWindow, datetime]]:
    """When an operator could actually know each window (review C R1-F1): the hourly aggregate of the
    MIN_FLAGGED_HOURS-th flagged hour inside the window is complete one hour after that hour starts.
    (window.start + 3h is only right when the first flagged hours are contiguous — gaps are allowed.)"""
    out = []
    for w in windows:
        flagged = sorted(r["hour"] for r in rows
                         if r["equipment_code"] == w.equipment_code and r["sensor_name"] == w.sensor_name
                         and flag_kind(r.get("z_mean"), r.get("sd_ratio")) == w.kind and w.start <= r["hour"] < w.end)
        if len(flagged) >= MIN_FLAGGED_HOURS:
            out.append((w, flagged[MIN_FLAGGED_HOURS - 1] + timedelta(hours=1)))
    return out


def isolation_plan(alerts: Sequence[Tuple[AnomalyWindow, datetime]], delay_h: float) -> List[Tuple[str, datetime]]:
    """Operator rule (no ground truth): isolate the tool `delay_h` after the alert is confirmed.
    One isolation per tool (earliest)."""
    first: Dict[str, datetime] = {}
    for w, confirmed in alerts:
        t = confirmed + timedelta(hours=delay_h)
        if w.equipment_code not in first or t < first[w.equipment_code]:
            first[w.equipment_code] = t
    return sorted(first.items())


def yield_pct(p: int, v: int) -> Optional[float]:
    return round(100.0 * p / v, 4) if v else None


# ---------------------------------------------------------------------------- data access (read-only except mitigation scenarios)

def pg_rows(sql: str, params=()) -> List[tuple]:
    from process.db import pg_connect
    conn = pg_connect(readonly=True)
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        conn.close()


def dataset_id(code: str) -> int:
    rows = pg_rows("SELECT dataset_id FROM synthetic_dataset WHERE dataset_code=%s AND status='complete' "
                   "ORDER BY dataset_version DESC LIMIT 1", (code,))
    if not rows:
        raise SystemExit(f"dataset {code} not complete")
    return rows[0][0]


def route_flow(route_ds: int) -> List[Dict]:
    rows = pg_rows("""
        SELECT rs.step_seq, rs.step_code, rs.equipment_type, rs.nominal_minutes, count(*) AS steps,
               round(avg(extract(epoch FROM h.start_time - h.queue_entered_at)) / 60, 2),
               round((percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM h.start_time - h.queue_entered_at)) / 60)::numeric, 2),
               round(max(extract(epoch FROM h.start_time - h.queue_entered_at)) / 60, 2),
               round(100.0 * avg(h.pinned_from_v1::int), 2),
               count(DISTINCT h.equipment_id)
        FROM lot_step_history h JOIN route_step rs ON rs.route_id = h.route_id AND rs.step_seq = h.step_seq
        WHERE h.dataset_id = %s GROUP BY 1,2,3,4 ORDER BY 1""", (route_ds,))
    cyc = pg_rows("""SELECT round(avg(c), 1), round((percentile_cont(0.95) WITHIN GROUP (ORDER BY c))::numeric, 1),
                            round(max(c), 1)
                     FROM (SELECT extract(epoch FROM max(end_time) - min(queue_entered_at)) / 60 AS c
                           FROM lot_step_history WHERE dataset_id = %s GROUP BY lot_id) s""", (route_ds,))[0]
    keys = ["step_seq", "step_code", "equipment_type", "nominal_minutes", "steps", "queue_mean_min",
            "queue_p95_min", "queue_max_min", "pinned_from_v1_pct", "tools"]
    out = [dict(zip(keys, [float(x) if hasattr(x, "as_integer_ratio") and not isinstance(x, int) else x
                           for x in r])) for r in rows]
    for o in out:
        o.update({"lot_cycle_mean_min": float(cyc[0]), "lot_cycle_p95_min": float(cyc[1]),
                  "lot_cycle_max_min": float(cyc[2])})
    return out


def jan_lot_steps(route_ds: int) -> List[LotStep]:
    """January-released lots; each step is assigned to its PROCESSING day (step start, UTC), the same day
    definition as sensor windows and truth cells (review C R1-F2)."""
    rows = pg_rows("""SELECT l.lot_code, rs.step_code, e.equipment_code, l.start_time, h.start_time
                      FROM lot_step_history h JOIN lot l USING (lot_id)
                      JOIN equipment e ON e.equipment_id = h.equipment_id
                      JOIN route_step rs ON rs.route_id = h.route_id AND rs.step_seq = h.step_seq
                      WHERE h.dataset_id = %s AND l.start_time >= %s AND l.start_time < %s""",
                   (route_ds, JAN[0], JAN[1]))
    return lot_steps_from_rows(rows)


def lot_steps_from_rows(rows: Iterable[Tuple]) -> List[LotStep]:
    """rows: (lot_code, step_code, equipment_code, lot_release_time, step_start_time). The cell day is the
    step's processing day in UTC — never the release day (review C R1-F2; tested across midnight)."""
    return [LotStep(lot, step, eq, processing_day(step_start)) for lot, step, eq, _release, step_start in rows]


def processing_day(step_start: datetime) -> str:
    if step_start.tzinfo is None:
        raise ValueError("step start must be timezone-aware")
    return step_start.astimezone(UTC).date().isoformat()


def scenario_lot_yield(ch, scenario_ids: Sequence[str]) -> Dict[str, Dict[str, Tuple[int, int]]]:
    """January lots (Synthetic lot_date, same window as the route/sensor analysis)."""
    res = ch.query("""SELECT scenario_id, lot_code, sum(scenario_pass_dies), sum(scenario_pass_dies + scenario_fail_dies)
                      FROM wafer_yield_scenario
                      WHERE scenario_id IN {s:Array(String)}
                        AND lot_code IN (SELECT DISTINCT lot_code FROM wafer_yield_enriched
                                         WHERE lot_date >= '2025-01-01' AND lot_date < '2025-02-01')
                      GROUP BY scenario_id, lot_code""",
                   parameters={"s": list(scenario_ids)}).result_rows
    out: Dict[str, Dict[str, Tuple[int, int]]] = {}
    for sid, lot, p, v in res:
        out.setdefault(sid, {})[lot] = (int(p), int(v))
    return out


def scenario_totals(ch) -> List[Dict]:
    res = ch.query("""
        SELECT s.scenario_id, s.scenario_kind, s.parent_scenario_id, s.spec_json,
               sum(v.scenario_pass_dies), sum(v.scenario_pass_dies + v.scenario_fail_dies), sum(v.synthetic_extra_fail),
               uniqExactIf(v.lot_code, v.synthetic_extra_fail > 0)
        FROM wafer_yield_scenario v JOIN synthetic_yield_scenario s USING (scenario_id)
        WHERE v.scenario_id NOT IN {sup:Array(String)}
        GROUP BY 1, 2, 3, 4 ORDER BY 1""", parameters={"sup": sorted(SUPERSEDED_SCENARIOS)}).result_rows
    jan = ch.query("""
        SELECT v.scenario_id, sum(v.scenario_pass_dies), sum(v.scenario_pass_dies + v.scenario_fail_dies)
        FROM wafer_yield_scenario v
        WHERE v.lot_code IN (SELECT lot_code FROM wafer_yield_enriched WHERE lot_date < '2025-02-01')
          AND v.scenario_id NOT IN {sup:Array(String)}
        GROUP BY 1""", parameters={"sup": sorted(SUPERSEDED_SCENARIOS)}).result_rows
    jan_map = {r[0]: (int(r[1]), int(r[2])) for r in jan}
    out = []
    for sid, kind, parent, spec, p, v, extra, lots in res:
        if sid in SUPERSEDED_SCENARIOS:
            continue
        spec = json.loads(spec)
        jp, jv = jan_map[sid]
        out.append({"scenario_id": sid, "kind": kind, "parent": parent, "loss_scale": spec.get("loss_scale"),
                    "isolations": json.dumps(spec.get("isolations", [])), "yield_all_pct": yield_pct(int(p), int(v)),
                    "yield_jan_pct": yield_pct(jp, jv), "lost_good_dies": int(extra), "affected_lots": int(lots)})
    base = next(o for o in out if o["kind"] == "baseline")
    for o in out:
        o["delta_all_pp"] = round(o["yield_all_pct"] - base["yield_all_pct"], 4)
        o["delta_jan_pp"] = round(o["yield_jan_pct"] - base["yield_jan_pct"], 4)
    return out


def cause_breakdown(ch) -> List[Dict]:
    res = ch.query("""
        SELECT scenario_id, cause_id, step_code, dictGet('equipment_dict', 'equipment_code', equipment_id),
               uniqExact(lot_code), count(), sum(extra_fail_dies), sum(pass_dies_before),
               round(avg(loss_rate), 4), min(step_start), max(step_start)
        FROM synthetic_yield_effect WHERE scenario_id NOT IN {sup:Array(String)}
        GROUP BY 1, 2, 3, 4 ORDER BY 1, 2""", parameters={"sup": sorted(SUPERSEDED_SCENARIOS)}).result_rows
    keys = ["scenario_id", "cause_id", "step_code", "equipment_code", "lots", "wafers", "lost_good_dies",
            "pass_dies_before", "mean_loss_rate", "first_step_start", "last_step_start"]
    out = [dict(zip(keys, r)) for r in res]
    for o in out:
        o["affected_wafer_yield_drop_pct_of_pass"] = round(100 * o["lost_good_dies"] / o["pass_dies_before"], 3) \
            if o["pass_dies_before"] else None
    return out


def detect_v2(ch, sensor_ds: int) -> Tuple[List[AnomalyWindow], List[Dict]]:
    sql = (ANALYTICS_DIR / "queries" / "008_sensor_v2_anomaly_hours.sql").read_text()
    res = ch.query(sql, parameters={"dataset_id": sensor_ds})
    rows = [dict(zip(res.column_names, r)) for r in res.result_rows]
    for r in rows:
        if r["hour"].tzinfo is None:
            r["hour"] = r["hour"].replace(tzinfo=UTC)
    return group_windows(rows), rows


def ensure_mitigation_scenarios(alerts: Sequence[Tuple[AnomalyWindow, datetime]]) -> List[Dict]:
    """Create {MITIGATION_PREFIX}{h} scenarios once (immutable). Existing ones must have the same isolations."""
    from process.db import ch_client
    from process.synthetic_yield import Isolation, ScenarioSpec, load_spec, run_scenarios
    raw, causes, _ = load_spec()
    ch = ch_client(readonly=True)
    existing = {r[0]: json.loads(r[1]) for r in ch.query(
        "SELECT scenario_id, spec_json FROM synthetic_yield_scenario WHERE scenario_kind='mitigation'").result_rows}
    todo, notes = [], []
    for d in MITIGATION_DELAYS_H:
        plan = isolation_plan(alerts, d)
        spec = ScenarioSpec(f"{MITIGATION_PREFIX}{d}", "mitigation", tuple(causes.values()), 1.0,
                            tuple(Isolation(eq, t) for eq, t in plan), "Y1_anomaly",
                            {"rule": f"isolate tool {d}h (response delay) after the alert is confirmed = end of the "
                                     f"hour of the {MIN_FLAGGED_HOURS}rd flagged hour in the sensor-v2 window",
                             "detection_source": "008 query (elapsed 7-day baseline)"})
        if spec.scenario_id in existing:
            if existing[spec.scenario_id]["isolations"] != spec.to_json()["isolations"]:
                raise SystemExit(f"{spec.scenario_id} exists with different isolations — use a new id")
            notes.append({"scenario_id": spec.scenario_id, "status": "exists"})
        else:
            todo.append(spec)
    if todo:
        notes.extend(run_scenarios(todo, raw))
    return notes


# ---------------------------------------------------------------------------- report

def write_csv(name: str, rows: Sequence[Dict]) -> Path:
    path = ANALYSIS_DIR / name
    if not rows:
        path.write_text("")
        return path
    with path.open("w", newline="") as f:
        fields = list(dict.fromkeys(k for r in rows for k in r))
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    return path


def main() -> int:
    ch = get_readonly_client()
    route_ds, sensor_ds = dataset_id(ROUTE_DATASET_CODE), dataset_id(SENSOR_DATASET_CODE)
    truth = json.loads(GROUND_TRUTH.read_text())["scenarios"]
    from process.synthetic_yield import load_spec
    _, causes, _ = load_spec()
    cause_step = {c.cause_id: c.step_code for c in causes.values()}

    # A. route
    flow = route_flow(route_ds)
    # Sensor detection (no ground truth), then evaluation
    windows, scored_rows = detect_v2(ch, sensor_ds)
    scored_hours = len(scored_rows)
    alerts = confirmed_alerts(scored_rows, windows)
    det_eval, det_fp = evaluate(windows, truth)
    onset = {t["scenario_id"]: datetime.fromisoformat(t["start_time"]) for t in truth}
    for r in det_eval:   # window-start delay is retrospective; confirmation delay is what an operator gets
        t = next(t for t in truth if t["scenario_id"] == r["scenario_id"])
        conf = [c for w, c in alerts if w.equipment_code == t["equipment_code"] and w.sensor_name == t["sensor_name"]
                and w.start < datetime.fromisoformat(t["end_time"]) and w.end > onset[r["scenario_id"]]]
        r["confirmed_delay_hours"] = round((min(conf) - onset[r["scenario_id"]]).total_seconds() / 3600, 1) \
            if conf else None
    # E. mitigation scenarios derived from detection only
    mit_notes = ensure_mitigation_scenarios(alerts)
    # C. scenario totals
    totals = scenario_totals(ch)
    breakdown = cause_breakdown(ch)
    # B + D. per-step tool-vs-fleet, real (baseline) and synthetic anomaly
    steps = jan_lot_steps(route_ds)
    ly = scenario_lot_yield(ch, ["Y1_baseline", "Y1_anomaly"])
    real_cells = per_step_tool_day(steps, ly["Y1_baseline"])
    anom_cells = per_step_tool_day(steps, ly["Y1_anomaly"])
    tcells = truth_cells(truth, cause_step)
    real_flags = attach_sensor_evidence(flag_candidates(real_cells), windows)
    anom_flags = attach_sensor_evidence(flag_candidates(anom_cells), windows)
    real_score, anom_score = score_candidates(real_flags, tcells), score_candidates(anom_flags, tcells)
    high_only = [f for f in anom_flags if f["confidence"] == "high"]
    high_score = score_candidates(high_only, tcells)
    real_high = [f for f in real_flags if f["confidence"] == "high"]

    base = next(t for t in totals if t["scenario_id"] == "Y1_anomaly")
    for t in totals:
        if t["kind"] == "mitigation":
            t["loss_avoided_pct_of_anomaly"] = round(100 * (1 - t["lost_good_dies"] / base["lost_good_dies"]), 2)
    mitig = []
    truth_end = {t["equipment_code"]: datetime.fromisoformat(t["end_time"]) for t in truth}
    truth_start = {t["equipment_code"]: datetime.fromisoformat(t["start_time"]) for t in truth}
    for d in MITIGATION_DELAYS_H:
        for eq, t in isolation_plan(alerts, d):
            mitig.append({"delay_h": d, "equipment_code": eq, "isolate_from": t.isoformat(),
                          "hours_after_true_onset": round((t - truth_start[eq]).total_seconds() / 3600, 1)
                          if eq in truth_start else None,
                          "isolated_hours_until_true_end_eval_only":
                              round(max(0.0, (truth_end[eq] - t).total_seconds() / 3600), 1) if eq in truth_end else None})

    out = {
        "route_flow": write_csv("phase5b_route_flow.csv", flow),
        "detection": write_csv("phase5b_sensor_v2_detection.csv",
                               [{**r, "detected_kinds": ";".join(r["detected_kinds"])} for r in det_eval]),
        "scenarios": write_csv("phase5b_scenario_comparison.csv", totals),
        "causes": write_csv("phase5b_cause_breakdown.csv", breakdown),
        "real_cells": write_csv("phase5b_real_step_tool_day.csv", real_cells),
        "candidates": write_csv("phase5b_candidate_causes.csv", anom_flags),
        "real_flags": write_csv("phase5b_real_flags_negative_control.csv", real_flags),
        "mitigation": write_csv("phase5b_mitigation_isolations.csv", mitig),
    }
    summary = {"disclaimer": DISCLAIMER, "route_dataset_id": route_ds, "sensor_dataset_id": sensor_ds,
               "scored_hours": scored_hours,
               "windows": [{"equipment_code": w.equipment_code, "sensor": w.sensor_name, "kind": w.kind,
                            "start": w.start.isoformat(), "end": w.end.isoformat(), "flagged_hours": w.flagged_hours,
                            "peak": round(w.peak_score, 2)} for w in windows],
               "detection_eval": det_eval, "detection_false_positive_windows": det_fp,
               "candidate_scores": {"real_baseline": real_score, "real_baseline_high_conf": len(real_high),
                                    "anomaly_all": anom_score, "anomaly_high_conf": high_score},
               "mitigation_scenarios": mit_notes,
               "superseded_scenarios": {"ids": sorted(SUPERSEDED_SCENARIOS),
                                        "reason": "isolation at window start + 3h on a ROWS-168 baseline used "
                                                  "information not yet available (review C R1-F1/F3)"},
               "confirmed_alerts": [{"equipment_code": w.equipment_code, "sensor": w.sensor_name,
                                     "window_start": w.start.isoformat(), "confirmed_at": c.isoformat()}
                                    for w, c in alerts],
               # repo-relative: absolute paths would leak the local home directory into committed outputs
               "outputs": {k: v.relative_to(REPO_ROOT).as_posix() for k, v in out.items()}}
    (ANALYSIS_DIR / "phase5b_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    print(json.dumps({"scenarios": totals, "candidate_scores": summary["candidate_scores"],
                      "detection": det_eval, "mitigation": mit_notes}, indent=2, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
