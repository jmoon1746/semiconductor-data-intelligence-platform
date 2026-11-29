"""Sensor v2 unit tests (no DB).  python3 -B -m unittest discover -s streaming -p "test_sensor_v2.py" """
import unittest
from datetime import datetime, timedelta, timezone

from sensor_generator import Scenario, build_sensor_specs
from sensor_v2 import (Equipment, Step, baseline_at, generate, generation_status, step_events, to_message, v1_status)

T0 = datetime(2025, 1, 10, 6, tzinfo=timezone.utc)


def etch():
    return Equipment(7, "ETCH-02", "Etcher",
                     tuple(build_sensor_specs("Etcher", {"chamber_pressure_target": "45 mTorr"})))


class ListSink:
    def __init__(self):
        self.lines = []

    def write(self, line):
        self.lines.append(line)


class SensorV2Test(unittest.TestCase):
    def test_states_cover_short_step(self):
        spec = etch().sensors[0]
        states = [baseline_at(i * 60, spec, 14)[1] for i in range(14)]
        self.assertEqual(states[:2], ["stabilization"] * 2)
        self.assertEqual(states[-2:], ["shutdown"] * 2)
        self.assertEqual(states.count("processing"), 10)

    def test_event_count_and_step_fields(self):
        st = Step(1, "lot1", 2, 7, T0, T0 + timedelta(minutes=14))
        evs = step_events(st, etch(), 60, 1)
        self.assertEqual(len(evs), 14 * len(etch().sensors))
        self.assertTrue(all(e.step_seq == 2 and e.lot_id == 1 for e in evs))
        self.assertTrue(all(st.start_time <= e.event_time < st.end_time for e in evs))

    def test_deterministic_and_version_namespaced(self):
        st = Step(1, "lot1", 2, 7, T0, T0 + timedelta(minutes=14))
        a, b = step_events(st, etch(), 60, 1), step_events(st, etch(), 60, 1)
        self.assertEqual(a, b)
        c = step_events(st, etch(), 60, 2)
        self.assertTrue({e.event_id for e in a}.isdisjoint({e.event_id for e in c}))

    def test_scenario_shifts_values_and_is_tagged(self):
        sc = Scenario("X", "ETCH-02", "chamber_pressure", "step_shift", T0, 0, 10, 0, 0.5)
        st = Step(1, "lot1", 2, 7, T0, T0 + timedelta(minutes=14))
        base = {(e.sensor_name, e.event_time): e.value for e in step_events(st, etch(), 60, 1)}
        hit = step_events(st, etch(), 60, 1, [sc])
        p = [e for e in hit if e.sensor_name == "chamber_pressure"]
        self.assertTrue(all(e.scenario_id == "X" for e in p))
        self.assertTrue(all(e.value > base[(e.sensor_name, e.event_time)] for e in p))
        self.assertTrue(all(e.scenario_id is None for e in hit if e.sensor_name != "chamber_pressure"))

    def test_too_short_step_rejected(self):
        with self.assertRaises(ValueError):
            step_events(Step(1, "lot1", 1, 7, T0, T0 + timedelta(minutes=4)), etch(), 60, 1)

    def test_message_carries_dataset_and_step(self):
        st = Step(1, "lot1", 3, 7, T0, T0 + timedelta(minutes=12))
        msg = to_message(step_events(st, etch(), 60, 1)[0], 42, T0)
        key, payload = msg.rstrip("\n").split("\t", 1)
        self.assertEqual(key, "ETCH-02")
        self.assertIn('"dataset_id":42', payload)
        self.assertIn('"step_seq":3', payload)

    def test_generate_stats(self):
        eq = etch()
        steps = [Step(i, f"lot{i}", 2, 7, T0 + timedelta(minutes=15 * i), T0 + timedelta(minutes=15 * i + 14))
                 for i in range(3)]
        sink = ListSink()
        st = generate({7: eq}, steps, 60, 5, 1, [], sink)
        self.assertEqual(st.events, len(sink.lines))
        self.assertEqual(st.steps, 3)


class GenerationStatusTest(unittest.TestCase):
    """Review B re-review R1-F3: a failed or empty generation can never be marked complete."""

    def test_failed_or_empty_generation_rejected(self):
        self.assertFalse(generation_status("failed", {"events": 10, "success": True})[0])
        self.assertFalse(generation_status("generating", {"events": 0, "steps": 0, "success": False})[0])
        self.assertFalse(generation_status("generating", {"events": 0})[0])
        self.assertFalse(generation_status("generating", {})[0])

    def test_successful_and_legacy_generation_accepted(self):
        self.assertTrue(generation_status("generating", {"events": 10, "success": True})[0])
        self.assertTrue(generation_status("complete", {"events": 2053095})[0])   # recorded before 'success'


class V1BaselineTest(unittest.TestCase):
    """Review B R1-F6: v1 preservation must be proven, never assumed."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.dir = Path(tempfile.mkdtemp())
        self.now = (3448426, 3448426, 506048946334179050)

    def test_missing_argument_is_not_a_pass(self):
        ok, why = v1_status(None, self.now)
        self.assertIsNone(ok)
        self.assertIn("no --v1-baseline", why)

    def test_nonexistent_file_is_not_a_pass(self):
        ok, why = v1_status(self.dir / "nope.txt", self.now)
        self.assertIsNone(ok)
        self.assertIn("unreadable", why)

    def test_malformed_mismatch_and_match(self):
        p = self.dir / "b.txt"
        p.write_text("1 2")
        self.assertIsNone(v1_status(p, self.now)[0])
        p.write_text("3448426\t3448426\t1\n")
        self.assertIs(v1_status(p, self.now)[0], False)
        p.write_text("3448426\t3448426\t506048946334179050\n")
        self.assertEqual(v1_status(p, self.now), (True, "match"))


if __name__ == "__main__":
    unittest.main()
