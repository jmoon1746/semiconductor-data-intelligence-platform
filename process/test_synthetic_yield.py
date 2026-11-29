"""Unit tests for the synthetic yield model (no DB).  python3 -m unittest process.test_synthetic_yield"""
import unittest
from datetime import datetime, timedelta, timezone

import json

from process.synthetic_yield import (Cause, Effect, Isolation, ScenarioSpec, SpecError, StepHit, Wafer, check_bounds,
                                     check_dataset_link, compute_effects, effects_hash, jitter, load_spec,
                                     rebuild_scenario, spec_from_json, write_scenario)
from sensor_generator import Scenario

T0 = datetime(2025, 1, 10, tzinfo=timezone.utc)
SENSOR = Scenario("C1", "ETCH-02", "chamber_pressure", "gradual_drift", T0, 10, 10, 0, 0.2)  # ramp 10h, hold 10h
CAUSE = Cause("C1", "ETCH-02", "ETCH", 0.2, SENSOR)


def hit(lot, hours, eq="ETCH-02", step="ETCH"):
    return StepHit(lot, f"lot{lot}", 2, step, 7, eq, T0 + timedelta(hours=hours))


def wafers(lots, n=5, passes=100):
    return {f"lot{l}": [Wafer(f"lot{l}", i, passes) for i in range(1, n + 1)] for l in lots}


class YieldModelTest(unittest.TestCase):
    def test_baseline_has_no_effects(self):
        self.assertEqual(compute_effects(ScenarioSpec("b", "baseline", ()), [hit(1, 12)], wafers([1]), 1), [])

    def test_intensity_scales_loss_and_window_respected(self):
        hits = [hit(1, -1), hit(2, 5), hit(3, 15), hit(4, 25)]          # before, ramp 50 %, hold, after
        eff = compute_effects(ScenarioSpec("a", "anomaly", (CAUSE,)), hits, wafers([1, 2, 3, 4]), 1)
        lots = {e.lot_code for e in eff}
        self.assertEqual(lots, {"lot2", "lot3"})
        r2 = {e.loss_rate for e in eff if e.lot_code == "lot2"}
        r3 = {e.loss_rate for e in eff if e.lot_code == "lot3"}
        self.assertAlmostEqual(r2.pop(), 0.1)
        self.assertAlmostEqual(r3.pop(), 0.2)

    def test_other_tool_or_step_unaffected(self):
        hits = [hit(1, 15, eq="ETCH-01"), hit(2, 15, step="DEPO")]
        self.assertEqual(compute_effects(ScenarioSpec("a", "anomaly", (CAUSE,)), hits, wafers([1, 2]), 1), [])

    def test_bounds_hold_even_with_extreme_scale_and_overlapping_causes(self):
        c2 = Cause("C2", "ETCH-02", "ETCH", 0.9, SENSOR)
        w = wafers([1, 2], passes=7)
        w["lot2"].append(Wafer("lot2", 9, 0))
        eff = compute_effects(ScenarioSpec("x", "sensitivity", (CAUSE, c2), loss_scale=10), [hit(1, 15), hit(2, 15)], w, 3)
        self.assertEqual(check_bounds(eff, w), [])
        per = {}
        for e in eff:
            per[(e.lot_code, e.wafer_index)] = per.get((e.lot_code, e.wafer_index), 0) + e.extra_fail_dies
        self.assertTrue(all(v <= 7 for v in per.values()))
        self.assertTrue(all(0 <= e.loss_rate <= 1 for e in eff))

    def test_deterministic_and_input_order_independent(self):
        hits = [hit(i, 12 + i % 5) for i in range(1, 20)]
        w = wafers(range(1, 20))
        a = compute_effects(ScenarioSpec("a", "anomaly", (CAUSE,)), hits, w, 42)
        b = compute_effects(ScenarioSpec("a", "anomaly", (CAUSE,)), list(reversed(hits)), w, 42)
        self.assertEqual(effects_hash(a), effects_hash(b))
        c = compute_effects(ScenarioSpec("a", "anomaly", (CAUSE,)), hits, w, 43)
        self.assertNotEqual(effects_hash(a), effects_hash(c))

    def test_jitter_range_and_pairing(self):
        vals = [jitter(1, "C1", f"lot{i}", 1, 0.2) for i in range(500)]
        self.assertTrue(all(-0.2 <= v < 0.2 for v in vals))
        self.assertEqual(jitter(1, "C1", "lot1", 1, 0.2), jitter(1, "C1", "lot1", 1, 0.2))

    def test_isolation_removes_later_lots_only(self):
        hits = [hit(1, 12), hit(2, 16)]
        spec = ScenarioSpec("m", "mitigation", (CAUSE,), isolations=(Isolation("ETCH-02", T0 + timedelta(hours=14)),))
        lots = {e.lot_code for e in compute_effects(spec, hits, wafers([1, 2]), 1)}
        self.assertEqual(lots, {"lot1"})

    def test_monotone_in_loss_scale(self):
        hits = [hit(i, 15) for i in range(1, 30)]
        w = wafers(range(1, 30))
        tot = [sum(e.extra_fail_dies for e in compute_effects(ScenarioSpec("s", "sensitivity", (CAUSE,), loss_scale=s),
                                                               hits, w, 1)) for s in (0.5, 1, 2)]
        self.assertLess(tot[0], tot[1])
        self.assertLess(tot[1], tot[2])

    def test_bad_kind_rejected(self):
        with self.assertRaises(ValueError):
            compute_effects(ScenarioSpec("r", "real", (CAUSE,)), [], {}, 1)

    def test_spec_file_consistent_with_sensor_v2(self):
        raw, causes, specs = load_spec()
        self.assertEqual({c.equipment_code for c in causes.values()}, {"ETCH-02", "DEPO-01", "CMP-03"})
        self.assertIn("baseline", {s.kind for s in specs})
        self.assertTrue(all(0 < c.max_loss_rate <= 1 for c in causes.values()))


class _Result:
    def __init__(self, rows):
        self.result_rows = rows


class FakeCH:
    """Minimal in-memory stand-in for the two ClickHouse tables write_scenario touches."""

    def __init__(self, fail_on_table=None):
        self.tables = {"synthetic_yield_effect": [], "synthetic_yield_scenario": []}
        self.fail_on_table = fail_on_table

    def query(self, sql, parameters=None):
        table = "synthetic_yield_effect" if "synthetic_yield_effect" in sql else "synthetic_yield_scenario"
        return _Result([[sum(1 for r in self.tables[table] if r[0] == parameters["s"])]])

    def insert(self, table, rows, column_names=None):
        if table == self.fail_on_table:
            self.fail_on_table = None          # fail once, like a transient error
            raise ConnectionError("simulated failure")
        self.tables[table].extend(rows)


class ReviewBFixesTest(unittest.TestCase):
    """Review B R1-F1..F5 regressions."""

    def setUp(self):
        self.spec = ScenarioSpec("a", "anomaly", (CAUSE,))
        self.hits = [hit(1, 15), hit(2, 15)]
        self.w = wafers([1, 2])
        self.eff = compute_effects(self.spec, self.hits, self.w, 1)

    def test_retry_after_partial_write_is_refused_not_duplicated(self):
        ch = FakeCH(fail_on_table="synthetic_yield_scenario")
        with self.assertRaises(ConnectionError):
            write_scenario(ch, self.spec, self.eff, (1, 1, 3), 1, 0.2)
        self.assertEqual(len(ch.tables["synthetic_yield_effect"]), len(self.eff))   # orphans left behind
        with self.assertRaises(SystemExit) as cm:
            write_scenario(ch, self.spec, self.eff, (1, 1, 3), 1, 0.2)
        self.assertIn("orphan", str(cm.exception))
        self.assertEqual(len(ch.tables["synthetic_yield_effect"]), len(self.eff))   # not doubled
        self.assertEqual(ch.tables["synthetic_yield_scenario"], [])

    def test_clean_write_then_immutable(self):
        ch = FakeCH()
        write_scenario(ch, self.spec, self.eff, (1, 1, 3), 1, 0.2)
        with self.assertRaises(SystemExit):
            write_scenario(ch, self.spec, self.eff, (1, 1, 3), 1, 0.2)

    def test_repeated_step_applies_cause_once_per_lot(self):
        twice = [StepHit(1, "lot1", 2, "ETCH", 7, "ETCH-02", T0 + timedelta(hours=15)),
                 StepHit(1, "lot1", 5, "ETCH", 7, "ETCH-02", T0 + timedelta(hours=16))]
        once = compute_effects(self.spec, twice[:1], wafers([1]), 1)
        both = compute_effects(self.spec, twice, wafers([1]), 1)
        self.assertEqual(sum(e.extra_fail_dies for e in both), sum(e.extra_fail_dies for e in once))
        self.assertEqual({e.step_seq for e in both}, {2})                    # earliest qualifying pass
        self.assertEqual(check_bounds(both, wafers([1])), [])

    def test_repeated_step_uses_next_pass_if_first_is_isolated_or_outside_window(self):
        twice = [StepHit(1, "lot1", 2, "ETCH", 7, "ETCH-02", T0 - timedelta(hours=1)),   # before the window
                 StepHit(1, "lot1", 5, "ETCH", 7, "ETCH-02", T0 + timedelta(hours=15))]
        eff = compute_effects(self.spec, twice, wafers([1]), 1)
        self.assertEqual({e.step_seq for e in eff}, {5})

    def test_check_bounds_flags_double_application(self):
        dup = self.eff + [self.eff[0]]
        self.assertTrue(any("applied 2x" in e for e in check_bounds(dup, self.w)))

    def test_persisted_change_with_same_count_changes_hash(self):
        e0 = self.eff[0]
        changed = [Effect(**{**e0.__dict__, "extra_fail_dies": e0.extra_fail_dies + 1})] + self.eff[1:]
        self.assertEqual(len(changed), len(self.eff))
        self.assertNotEqual(effects_hash(changed), effects_hash(self.eff))

    def test_naive_and_aware_step_start_hash_equal(self):
        naive = [Effect(**{**e.__dict__, "step_start": e.step_start.replace(tzinfo=None)}) for e in self.eff]
        self.assertEqual(effects_hash(naive), effects_hash(self.eff))

    def test_snapshot_v2_regenerates_without_config(self):
        d = json.loads(json.dumps(self.spec.to_json(seed=1, jitter_rel=0.2)))
        rebuilt, jit = spec_from_json(d, {}, 0.99)            # empty config, wrong default jitter: not used
        self.assertEqual(jit, 0.2)
        self.assertEqual(effects_hash(compute_effects(rebuilt, self.hits, self.w, 1, jit)), effects_hash(self.eff))

    def test_legacy_snapshot_must_match_config(self):
        legacy = self.spec.to_json()                          # no snapshot_version, no seed
        spec, _ = spec_from_json(legacy, {"C1": CAUSE}, 0.2)
        self.assertEqual(spec.causes[0].max_loss_rate, CAUSE.max_loss_rate)
        changed = Cause("C1", "ETCH-02", "ETCH", 0.5, SENSOR)
        with self.assertRaises(SpecError):
            spec_from_json(legacy, {"C1": changed}, 0.2)
        with self.assertRaises(SpecError):
            spec_from_json(legacy, {}, 0.2)

    def test_dataset_link_checks(self):
        good = {"route_dataset_id": 1, "scenarios": "s.json", "window": ["2025-01-01", "2025-02-01"],
                "scenarios_sha256": "abc"}
        self.assertEqual(check_dataset_link(1, good, "s.json", [CAUSE], "abc"), [])
        self.assertTrue(check_dataset_link(2, good, "s.json", [CAUSE], "abc"))
        self.assertTrue(check_dataset_link(1, good, "other.json", [CAUSE], "abc"))
        self.assertTrue(check_dataset_link(1, {**good, "window": ["2025-01-11", "2025-02-01"]}, "s.json", [CAUSE], "abc"))
        self.assertTrue(check_dataset_link(1, {**good, "window": None}, "s.json", [CAUSE], "abc"))

    def test_same_path_changed_definitions_rejected(self):
        """Review B re-review R1-F1: the file name matching is not enough."""
        import tempfile
        from pathlib import Path
        from sensor_v2 import scenario_definitions_digest
        d = Path(tempfile.mkdtemp())
        spec = {"scenarios": [{"scenario_id": "C1", "equipment_code": "ETCH-02", "sensor_name": "chamber_pressure",
                               "anomaly_type": "gradual_drift", "start_time": "2025-01-10T00:00:00Z",
                               "ramp_hours": 10, "hold_hours": 10, "recovery_hours": 0, "magnitude_rel": 0.2}]}
        p = d / "s.json"
        p.write_text(json.dumps(spec))
        recorded = scenario_definitions_digest(p)
        p.write_text(json.dumps(spec, indent=4))                              # formatting only → same digest
        self.assertEqual(scenario_definitions_digest(p), recorded)
        spec["scenarios"][0]["hold_hours"] = 30                               # same path, different definition
        p.write_text(json.dumps(spec))
        params = {"route_dataset_id": 1, "scenarios": "s.json", "window": ["2025-01-01", "2025-02-01"],
                  "scenarios_sha256": recorded}
        errs = check_dataset_link(1, params, "s.json", [CAUSE], scenario_definitions_digest(p))
        self.assertTrue(any("changed" in e for e in errs))
        self.assertTrue(any("no scenario definitions digest" in e for e in
                            check_dataset_link(1, {**params, "scenarios_sha256": None}, "s.json", [CAUSE], "x")))

    def test_v2_hash_covers_every_persisted_field(self):
        """Review B re-review R1-F2: provenance fields must change the hash."""
        e0 = self.eff[0]
        for field, value in (("lot_id", e0.lot_id + 1), ("step_code", "DEPO"),
                             ("window_start", e0.window_start + timedelta(hours=1)),
                             ("window_end", e0.window_end + timedelta(hours=1)), ("intensity", e0.intensity / 2)):
            changed = [Effect(**{**e0.__dict__, field: value})] + self.eff[1:]
            with self.subTest(field=field):
                self.assertNotEqual(effects_hash(changed), effects_hash(self.eff))
                self.assertEqual(effects_hash(changed, 1), effects_hash(self.eff, 1))   # the old blind spot
        with self.assertRaises(ValueError):
            effects_hash(self.eff, 3)

    def test_v2_hash_covers_effect_model(self):
        """Review B re-review R2-F1."""
        e0 = self.eff[0]
        self.assertEqual(e0.effect_model, "lot_uniform")
        changed = [Effect(**{**e0.__dict__, "effect_model": "edge_ring"})] + self.eff[1:]
        self.assertNotEqual(effects_hash(changed), effects_hash(self.eff))

    def test_v2_snapshot_rebuild_never_loads_config(self):
        """Review B re-review R2-F2: a complete snapshot must verify even if the config file is gone."""
        def missing():
            raise FileNotFoundError("config removed")
        d = json.loads(json.dumps(self.spec.to_json(seed=1, jitter_rel=0.2)))
        spec, jit = rebuild_scenario(d, missing)
        self.assertEqual((spec.scenario_id, jit), ("a", 0.2))
        with self.assertRaises(FileNotFoundError):                 # legacy still needs it → reported per scenario
            rebuild_scenario(self.spec.to_json(), missing)

    def test_new_snapshots_record_hash_version(self):
        self.assertEqual(self.spec.to_json(seed=1, jitter_rel=0.2)["effects_hash_version"], 2)
        self.assertNotIn("effects_hash_version", self.spec.to_json())


if __name__ == "__main__":
    unittest.main()
