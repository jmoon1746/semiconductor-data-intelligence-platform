"""analytics/sensor_analysis.py 순수 함수 테스트 — DB 없이 실행한다."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sensor_analysis as sa  # noqa: E402

T0 = datetime(2025, 1, 10, tzinfo=timezone.utc)


def row(h, z=0.0, sd=1.0, eq="ETCH-02", sensor="chamber_pressure"):
    return {"equipment_code": eq, "sensor_name": sensor, "hour": T0 + timedelta(hours=h), "z_mean": z, "sd_ratio": sd}


class TestFlagging(unittest.TestCase):
    def test_flag_kind(self):
        self.assertEqual(sa.flag_kind(6.0, 1.0), "mean_shift")
        self.assertEqual(sa.flag_kind(-6.0, 1.0), "mean_shift")
        self.assertEqual(sa.flag_kind(1.0, 3.0), "variance_increase")
        self.assertIsNone(sa.flag_kind(1.0, 1.0))
        self.assertIsNone(sa.flag_kind(None, None))

    def test_groups_consecutive_hours_and_tolerates_small_gaps(self):
        rows = [row(0, 6), row(1, 7), row(3, 9), row(4, 6)]        # 2시간 끊김 -> 같은 구간
        (w,) = sa.group_windows(rows)
        self.assertEqual((w.start, w.end, w.flagged_hours, w.peak_score, w.direction),
                         (T0, T0 + timedelta(hours=5), 4, 9, "up"))

    def test_short_runs_and_large_gaps_are_not_windows(self):
        rows = [row(0, 6), row(1, 6), row(10, 6), row(11, 6), row(12, 6)]
        (w,) = sa.group_windows(rows)
        self.assertEqual(w.start, T0 + timedelta(hours=10))

    def test_different_sensor_or_kind_split_windows(self):
        rows = [row(0, 6), row(1, 6), row(2, 6), row(3, 0, 3.0), row(4, 0, 3.0), row(5, 0, 3.0)]
        kinds = [w.kind for w in sa.group_windows(rows)]
        self.assertEqual(kinds, ["mean_shift", "variance_increase"])


class TestEvaluate(unittest.TestCase):
    def test_detection_delay_and_false_positive(self):
        windows = sa.group_windows([row(2, 6), row(3, 6), row(4, 6),
                                    row(50, 6, eq="DEPO-01"), row(51, 6, eq="DEPO-01"), row(52, 6, eq="DEPO-01")])
        truth = [{"scenario_id": "S1", "anomaly_type": "gradual_drift", "equipment_code": "ETCH-02",
                  "sensor_name": "chamber_pressure", "start_time": T0.isoformat(),
                  "end_time": (T0 + timedelta(hours=24)).isoformat()},
                 {"scenario_id": "S9", "anomaly_type": "step_shift", "equipment_code": "CMP-01",
                  "sensor_name": "spindle_torque", "start_time": T0.isoformat(),
                  "end_time": (T0 + timedelta(hours=24)).isoformat()}]
        results, fp = sa.evaluate(windows, truth)
        self.assertEqual([(r["scenario_id"], r["detected"], r["delay_hours"]) for r in results],
                         [("S1", True, 2.0), ("S9", False, None)])
        self.assertEqual(fp, 1)


class TestStatistics(unittest.TestCase):
    def test_bootstrap_is_deterministic_and_brackets_estimate(self):
        a, b = [0.9, 0.92, 0.95, 0.91], [0.88, 0.9, 0.89, 0.87]
        r1, r2 = sa.bootstrap_mean_diff(a, b), sa.bootstrap_mean_diff(a, b)
        self.assertEqual(r1, r2)
        self.assertLessEqual(r1[1], r1[0])
        self.assertGreaterEqual(r1[2], r1[0])

    def test_did_removes_shared_time_effect(self):
        # 대상 장비와 다른 장비 모두 구간 안에서 +0.05 — 공통 시간 효과만 있으므로 이중차분은 0.
        t_in, t_out = [0.95, 0.96, 0.94], [0.90, 0.91, 0.89]
        o_in, o_out = [0.95, 0.94, 0.96, 0.95], [0.90, 0.89, 0.91, 0.90]
        did, lo, hi = sa.did_bootstrap(t_in, t_out, o_in, o_out)
        self.assertAlmostEqual(did, 0.0, places=9)
        self.assertLessEqual(lo, 0.0)
        self.assertGreaterEqual(hi, 0.0)
        naive, n_lo, _ = sa.bootstrap_mean_diff(t_in, t_out)
        self.assertGreater(n_lo, 0)                  # 단순 비교는 '효과 있음'으로 오인한다


if __name__ == "__main__":
    unittest.main()
