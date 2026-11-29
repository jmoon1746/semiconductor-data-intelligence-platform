"""streaming/sensor_generator.py 단위 테스트 — DB·Kafka 없이 실행한다.

실행: python3 -B -m unittest discover -s streaming -p "test_sensor_generator.py" -v
"""
import json
import statistics
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sensor_generator as sg  # noqa: E402

UTC = timezone.utc
T0 = datetime(2025, 1, 10, 0, 0, tzinfo=UTC)

ETCH_CONFIG = {"chamber_pressure_target": "45 mTorr", "process_temp_c": "60"}
ETCH = sg.Equipment(3, "ETCH-02", "Etcher", tuple(sg.build_sensor_specs("Etcher", ETCH_CONFIG)))


def lot(code="lotA", start=T0, lot_id=1):
    return sg.Lot(lot_id, code, ETCH.equipment_id, start, start + timedelta(minutes=sg.LOT_MINUTES))


def scenario(**kw):
    base = dict(scenario_id="S", equipment_code="ETCH-02", sensor_name="chamber_pressure",
                anomaly_type="gradual_drift", start_time=T0, ramp_hours=1, hold_hours=1,
                recovery_hours=1, magnitude_rel=0.2)
    base.update(kw)
    return sg.Scenario(**base)


class TestSpecs(unittest.TestCase):
    def test_parse_quantity(self):
        self.assertEqual(sg.parse_quantity("45 mTorr"), (45.0, "mTorr"))
        self.assertEqual(sg.parse_quantity("1e-6 Torr"), (1e-6, "Torr"))
        self.assertEqual(sg.parse_quantity("60"), (60.0, None))
        self.assertIsNone(sg.parse_quantity("N/A"))
        self.assertIsNone(sg.parse_quantity(None))

    def test_targets_come_from_configuration(self):
        names = {s.name: s for s in ETCH.sensors}
        self.assertEqual(set(names), {"chamber_pressure", "chamber_temperature", "rf_power", "gas_flow"})
        self.assertEqual((names["chamber_pressure"].target, names["chamber_pressure"].unit), (45.0, "mTorr"))
        self.assertEqual(names["chamber_temperature"].target, 60.0)
        self.assertTrue(names["chamber_pressure"].source.startswith("equipment_configuration"))
        self.assertEqual(names["rf_power"].source, "design_assumption")

    def test_no_pressure_sensor_when_configuration_is_na(self):
        specs = sg.build_sensor_specs("Photolithography", {"chamber_pressure_target": "N/A", "process_temp_c": "23"})
        self.assertNotIn("chamber_pressure", {s.name for s in specs})


class TestLotEvents(unittest.TestCase):
    def test_count_states_and_lot_window(self):
        events = sg.lot_events(lot(), ETCH, 60)
        self.assertEqual(len(events), 120 * 4)
        self.assertTrue(all(lot().start_time <= e.event_time < lot().end_time for e in events))
        states = [e.process_state for e in events if e.sensor_name == "rf_power"]
        self.assertEqual((states.count("stabilization"), states.count("processing"), states.count("shutdown")),
                         (10, 100, 10))

    def test_deterministic_and_independent_of_order(self):
        a1 = sg.lot_events(lot("lotA"), ETCH, 60)
        sg.lot_events(lot("lotB", start=T0 + timedelta(hours=2), lot_id=2), ETCH, 60)
        a2 = sg.lot_events(lot("lotA"), ETCH, 60)
        self.assertEqual(a1, a2)

    def test_event_ids_unique_and_stable(self):
        events = sg.lot_events(lot(), ETCH, 60) + sg.lot_events(lot("lotB", T0 + timedelta(hours=2), 2), ETCH, 60)
        ids = [e.event_id for e in events]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(0 <= i < 2 ** 64 for i in ids))

    def test_processing_settles_near_target(self):
        events = [e for e in sg.lot_events(lot(), ETCH, 60)
                  if e.sensor_name == "chamber_pressure" and e.process_state == "processing"]
        mean = statistics.mean(e.value for e in events)
        self.assertAlmostEqual(mean, 45.0, delta=45.0 * 0.03)

    def test_values_respect_clamp(self):
        self.assertTrue(all(e.value >= 0 for e in sg.lot_events(lot(), ETCH, 60) if e.sensor_name == "rf_power"))


class TestScenarios(unittest.TestCase):
    def test_intensity_shape(self):
        s = scenario()
        self.assertEqual(s.intensity(T0 - timedelta(seconds=1)), 0.0)
        self.assertAlmostEqual(s.intensity(T0 + timedelta(minutes=30)), 0.5)
        self.assertEqual(s.intensity(T0 + timedelta(minutes=90)), 1.0)
        self.assertAlmostEqual(s.intensity(T0 + timedelta(minutes=150)), 0.5)
        self.assertEqual(s.intensity(T0 + timedelta(hours=3)), 0.0)

    def test_drift_only_affects_its_sensor_and_window(self):
        plain = sg.lot_events(lot(), ETCH, 60)
        drifted = sg.lot_events(lot(), ETCH, 60, [scenario()])
        for a, b in zip(plain, drifted):
            if b.sensor_name != "chamber_pressure" or not (T0 <= b.event_time < T0 + timedelta(hours=3)):
                self.assertEqual(a.value, b.value)
                self.assertIsNone(b.scenario_id)
        hold = [(a, b) for a, b in zip(plain, drifted) if b.sensor_name == "chamber_pressure"
                and T0 + timedelta(hours=1) <= b.event_time < T0 + timedelta(hours=2)]
        self.assertTrue(hold)
        for a, b in hold:
            self.assertAlmostEqual(b.value - a.value, 0.2 * 45.0, places=6)
            self.assertEqual(b.scenario_id, "S")

    def test_variance_increase_keeps_mean_scales_noise(self):
        s = scenario(anomaly_type="variance_increase", sensor_name="rf_power", magnitude_rel=4.0,
                     ramp_hours=0, hold_hours=2, recovery_hours=0)
        spec = next(sp for sp in ETCH.sensors if sp.name == "rf_power")

        def residuals(events):
            # 수렴 추세(baseline)를 빼고 잡음만 남긴다 — 같은 시드라 잡음 순서는 동일하다.
            return [e.value - sg.baseline_at((e.event_time - T0).total_seconds(), spec)[0]
                    for e in events if e.sensor_name == "rf_power" and e.process_state == "processing"]

        plain = residuals(sg.lot_events(lot(), ETCH, 60))
        noisy = residuals(sg.lot_events(lot(), ETCH, 60, [s]))
        for a, b in zip(plain, noisy):
            self.assertAlmostEqual(b, 4.0 * a, places=6)
        self.assertAlmostEqual(statistics.mean(noisy), 4.0 * statistics.mean(plain), places=6)

    def test_scenario_file_rejects_outcome_fields_and_unknown_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.json"
            raw = dict(scenario_id="X", equipment_code="ETCH-02", sensor_name="rf_power", anomaly_type="gradual_drift",
                       start_time="2025-01-01T00:00:00Z", ramp_hours=1, hold_hours=1, recovery_hours=1,
                       magnitude_rel=0.1)
            path.write_text(json.dumps({"scenarios": [dict(raw, failure_pattern="Center")]}))
            with self.assertRaises(ValueError):
                sg.load_scenarios(path)
            path.write_text(json.dumps({"scenarios": [dict(raw, anomaly_type="explode")]}))
            with self.assertRaises(ValueError):
                sg.load_scenarios(path)
            path.write_text(json.dumps({"scenarios": [raw]}))
            (s,) = sg.load_scenarios(path)
            self.assertEqual(s.start_time, datetime(2025, 1, 1, tzinfo=UTC))

    def test_repository_scenario_file_is_valid(self):
        scenarios = sg.load_scenarios(Path(__file__).resolve().parent / "scenarios" / "phase3_2025_01.json")
        self.assertEqual(len(scenarios), 3)


class TestMessage(unittest.TestCase):
    def test_message_format(self):
        ev = sg.lot_events(lot(), ETCH, 60)[0]
        line = sg.to_message(ev, datetime(2026, 11, 12, 1, 2, 3, 456789, tzinfo=UTC))
        key, payload = line.rstrip("\n").split(sg.KEY_SEPARATOR)
        self.assertEqual(key, "ETCH-02")
        body = json.loads(payload)
        self.assertEqual(set(body), {"event_id", "event_time", "equipment_id", "lot_id", "sensor_name",
                                     "process_state", "value", "produced_at"})
        self.assertEqual(body["event_time"], "2025-01-10 00:00:00.000")
        self.assertEqual(body["produced_at"], "2026-11-12 01:02:03.456")
        self.assertNotIn("scenario_id", body)   # 정답은 메시지로 새지 않는다

    def test_sink_failure_reports_how_far_it_got(self):
        class DyingSink:
            def __init__(self):
                self.n = 0

            def write(self, line):
                if self.n == 10:
                    raise sg.SinkError("producer exited")
                self.n += 1

        with self.assertRaises(sg.SinkError) as ctx:
            sg.generate({ETCH.equipment_id: ETCH}, [lot()], 600, [], DyingSink())
        self.assertEqual(ctx.exception.events_written, 10)

    def test_generate_with_file_sink_and_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            sink = sg.FileSink(Path(tmp) / "e.jsonl")
            stats = sg.generate({ETCH.equipment_id: ETCH}, [lot()], 600, [scenario()], sink)
            sink.close()
            lines = (Path(tmp) / "e.jsonl").read_text().splitlines()
            self.assertEqual((stats.events, stats.lots, len(lines)), (12 * 4, 1, 48))
            self.assertEqual(stats.scenario_lots["S"], ["lotA"])


if __name__ == "__main__":
    unittest.main()
