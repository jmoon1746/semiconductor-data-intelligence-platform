"""Tests for route_scenario_analysis: pure functions, plus a read-only run of query 008 on inline fixture rows
(skips without a local ClickHouse).
    python3 -B -m unittest discover -s analytics -p "test_route_scenario_analysis.py"
"""
import unittest
from datetime import datetime, timedelta, timezone

from route_scenario_analysis import (ANALYTICS_DIR, LotStep, attach_sensor_evidence, confirmed_alerts,
                                     flag_candidates, isolation_plan, lot_steps_from_rows, per_step_tool_day,
                                     processing_day, score_candidates, truth_cells)
from sensor_analysis import MIN_FLAGGED_HOURS, AnomalyWindow, group_windows

UTC = timezone.utc


def steps_and_yield():
    steps, ly = [], {}
    for i in range(30):
        tool = f"ETCH-0{i % 3 + 1}"
        lot = f"lot{i}"
        steps.append(LotStep(lot, "ETCH", tool, "2025-01-10"))
        steps.append(LotStep(lot, "DEPO", f"DEPO-0{(i // 3) % 3 + 1}", "2025-01-10"))
        ly[lot] = (80, 100) if tool == "ETCH-02" else (95, 100)
    return steps, ly


class AnalysisTest(unittest.TestCase):
    def test_tool_vs_other_tools_same_step_day(self):
        steps, ly = steps_and_yield()
        cells = {(c["step_code"], c["equipment_code"]): c for c in per_step_tool_day(steps, ly)}
        self.assertAlmostEqual(cells[("ETCH", "ETCH-02")]["diff_pp"], -15.0)
        self.assertAlmostEqual(cells[("ETCH", "ETCH-01")]["diff_pp"], 7.5)
        flags = flag_candidates(cells.values(), -2.0, 5)
        self.assertEqual({(f["step_code"], f["equipment_code"]) for f in flags}, {("ETCH", "ETCH-02")})

    def test_lots_without_yield_are_skipped(self):
        steps, ly = steps_and_yield()
        ly["lot1"] = (0, 0)
        cells = per_step_tool_day(steps, ly)
        etch2 = next(c for c in cells if c["equipment_code"] == "ETCH-02")
        self.assertEqual(etch2["lots"], 9)

    def test_sensor_evidence_sets_confidence(self):
        w = AnomalyWindow("ETCH-02", "chamber_pressure", "mean_shift", datetime(2025, 1, 10, 6, tzinfo=UTC),
                          datetime(2025, 1, 10, 12, tzinfo=UTC), 6, 8.0, "up")
        flags = [{"step_code": "ETCH", "equipment_code": "ETCH-02", "day": "2025-01-10"},
                 {"step_code": "ETCH", "equipment_code": "ETCH-02", "day": "2025-01-12"}]
        conf = [f["confidence"] for f in attach_sensor_evidence(flags, [w])]
        self.assertEqual(conf, ["high", "medium"])

    def test_truth_cells_and_scoring(self):
        truth = [{"scenario_id": "C1", "equipment_code": "ETCH-02", "start_time": "2025-01-10T06:00:00+00:00",
                  "end_time": "2025-01-12T01:00:00+00:00"},
                 {"scenario_id": "unrelated", "equipment_code": "X", "start_time": "2025-01-01T00:00:00+00:00",
                  "end_time": "2025-01-02T00:00:00+00:00"}]
        cells = truth_cells(truth, {"C1": "ETCH"})
        self.assertEqual(cells, {("ETCH", "ETCH-02", d) for d in ("2025-01-10", "2025-01-11", "2025-01-12")})
        s = score_candidates([{"step_code": "ETCH", "equipment_code": "ETCH-02", "day": "2025-01-11"},
                              {"step_code": "DEPO", "equipment_code": "DEPO-01", "day": "2025-01-11"}], cells)
        self.assertEqual((s["true_positive"], s["false_positive"]), (1, 1))
        self.assertAlmostEqual(s["recall"], 0.333)

    def test_isolation_plan_uses_confirmation_and_delay_earliest_per_tool(self):
        t0 = datetime(2025, 1, 10, 6, tzinfo=UTC)
        w1 = AnomalyWindow("ETCH-02", "p", "mean_shift", t0 + timedelta(hours=5), t0 + timedelta(hours=9), 4, 6, "up")
        w2 = AnomalyWindow("ETCH-02", "q", "mean_shift", t0, t0 + timedelta(hours=4), 4, 6, "up")
        plan = isolation_plan([(w1, t0 + timedelta(hours=8)), (w2, t0 + timedelta(hours=3))], 2)
        self.assertEqual(plan, [("ETCH-02", t0 + timedelta(hours=5))])

    def _rows(self, hours_flagged, t0):
        return [{"equipment_code": "CMP-03", "sensor_name": "spindle_torque", "hour": t0 + timedelta(hours=h),
                 "z_mean": 0.0, "sd_ratio": 3.0 if h in hours_flagged else 1.0} for h in range(10)]

    def test_confirmation_uses_third_flagged_hour_not_window_start_plus_3h(self):
        """Review C R1-F1: flagged at 0, 3, 6 (gaps allowed by group_windows) → confirmable at 7, not 3."""
        t0 = datetime(2025, 1, 24, tzinfo=UTC)
        rows = self._rows({0, 3, 6}, t0)
        windows = group_windows(rows)
        self.assertEqual(len(windows), 1)
        (w, confirmed), = confirmed_alerts(rows, windows)
        self.assertEqual(w.start, t0)
        self.assertEqual(confirmed, t0 + timedelta(hours=7))

    def test_confirmation_contiguous_equals_start_plus_3h(self):
        t0 = datetime(2025, 1, 24, tzinfo=UTC)
        rows = self._rows({2, 3, 4, 5}, t0)
        (w, confirmed), = confirmed_alerts(rows, group_windows(rows))
        self.assertEqual(confirmed, w.start + timedelta(hours=MIN_FLAGGED_HOURS))

    def test_processing_day_cells_cross_midnight(self):
        """Review C R1-F2: a lot released 23:00 but processed 00:30 next day belongs to the next day's cell."""
        steps = [LotStep("late", "ETCH", "ETCH-02", "2025-01-11")] + \
                [LotStep(f"l{i}", "ETCH", f"ETCH-0{i % 2 * 2 + 1}", "2025-01-11") for i in range(6)]
        ly = {"late": (70, 100), **{f"l{i}": (95, 100) for i in range(6)}}
        cells = per_step_tool_day(steps, ly)
        self.assertEqual({c["day"] for c in cells}, {"2025-01-11"})
        etch2 = next(c for c in cells if c["equipment_code"] == "ETCH-02")
        self.assertEqual(etch2["lots"], 1)


class ProcessingDayExtractionTest(unittest.TestCase):
    """Review C re-review R1-F1: exercise the real date extraction, not pre-assigned days."""

    def test_step_start_day_wins_over_release_day(self):
        release = datetime(2025, 1, 10, 23, 30, tzinfo=UTC)
        step = datetime(2025, 1, 11, 0, 40, tzinfo=UTC)
        (ls,) = lot_steps_from_rows([("lot1", "ETCH", "ETCH-02", release, step)])
        self.assertEqual(ls.day, "2025-01-11")

    def test_non_utc_offsets_are_normalised(self):
        kst = timezone(timedelta(hours=9))
        step = datetime(2025, 1, 11, 8, 30, tzinfo=kst)                 # = 2025-01-10 23:30 UTC
        self.assertEqual(processing_day(step), "2025-01-10")
        with self.assertRaises(ValueError):
            processing_day(datetime(2025, 1, 11, 0, 30))


class Query008BaselineWindowTest(unittest.TestCase):
    """Review C re-review R1-F2: run the real query 008 read-only against inline fixture rows (nothing is
    written to the database). Skips without a local ClickHouse."""

    T = datetime(2025, 3, 1, 12, tzinfo=UTC)

    @classmethod
    def setUpClass(cls):
        try:
            from yield_analysis import get_readonly_client
            cls.ch = get_readonly_client()
            cls.ch.query("SELECT 1")
            cls.eq = cls.ch.query("SELECT min(equipment_id) FROM sensor_hourly_stats_v2").result_rows[0][0]
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"local ClickHouse unavailable: {type(exc).__name__}")
        if not cls.eq:
            raise unittest.SkipTest("no v2 equipment to borrow an id from")

    def _run(self, hours_means):
        rows = []
        for h, mean in hours_means:
            t = self.T - timedelta(hours=h)
            rows.append(f"(99, '{t:%Y-%m-%d %H:%M:%S}', {self.eq}, 1, 'p', 'processing', 30, {30 * mean}, "
                        f"{30 * (mean * mean + 1.0)}, {mean}, {mean})")
        fixture = ("(SELECT * FROM values('dataset_id UInt32, hour DateTime(''UTC''), equipment_id UInt64, "
                   "step_seq UInt8, sensor_name String, process_state String, n UInt64, sum_value Float64, "
                   "sum_sq_value Float64, min_value Float64, max_value Float64', " + ", ".join(rows) + "))")
        sql = (ANALYTICS_DIR / "queries" / "008_sensor_v2_anomaly_hours.sql").read_text()
        self.assertEqual(sql.count("FROM sensor_hourly_stats_v2"), 1)
        sql = sql.replace("FROM sensor_hourly_stats_v2", "FROM " + fixture)
        res = self.ch.query(sql, parameters={"dataset_id": 99})
        out = [dict(zip(res.column_names, r)) for r in res.result_rows]
        return {r["hour"].replace(tzinfo=UTC) if r["hour"].tzinfo is None else r["hour"]: r for r in out}

    def test_baseline_is_elapsed_seven_days_not_168_rows(self):
        # sparse: 80 hourly rows inside the last 7 days with mean 10, a row exactly 7 days back with mean 50,
        # 120 older rows (8..13 days back) with mean 1000, and the scored hour itself with mean 99.
        data = [(h, 10.0) for h in range(1, 81)] + [(168, 50.0)] + [(h, 1000.0) for h in range(192, 312)] + [(0, 99.0)]
        out = self._run(data)
        r = out[self.T]
        expected = (80 * 10.0 + 50.0) / 81                    # boundary included, older excluded, current excluded
        self.assertAlmostEqual(r["base_mean"], expected, places=6)

    def test_insufficient_recent_history_is_not_scored(self):
        data = [(h, 10.0) for h in range(1, 40)] + [(h, 10.0) for h in range(200, 300)] + [(0, 10.0)]
        self.assertNotIn(self.T, self._run(data))            # < 72 hours inside the 7-day window


if __name__ == "__main__":
    unittest.main()
