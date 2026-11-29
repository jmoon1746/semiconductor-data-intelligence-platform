"""Unit tests for the synthetic route scheduler (no DB).  python3 -m unittest process.test_route"""
import unittest
from datetime import datetime, timedelta, timezone

from process.route import (R_SYN_6, LotRelease, RouteError, RouteStep, StepRecord, Tool, records_hash,
                           records_hash_legacy, route_definition_diff, route_rows, schedule, validate)

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
TYPES = ["Photolithography", "Etcher", "Deposition", "CMP", "Ion Implanter", "Furnace", "Wafer Handler"]
PREFIX = ["PHOTO", "ETCH", "DEPO", "CMP", "IMPL", "FURN", "HNDL"]


def make_tools():
    tools, eid = [], 2
    for ty, px in zip(TYPES, PREFIX):
        for i in range(1, 4):
            tools.append(Tool(eid, f"{px}-0{i}", ty))
            eid += 1
    return tools


def make_lots(n_bursts=12, per_burst=21):
    """v1-like release pattern: 21 lots every 2 hours, one per tool."""
    tools = make_tools()
    lots, lid = [], 1
    for b in range(n_bursts):
        for k in range(per_burst):
            lots.append(LotRelease(lid, f"lot{lid}", 100 + lid % 3, T0 + timedelta(hours=2 * b),
                                   tools[k % len(tools)].equipment_id))
            lid += 1
    return lots


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tools, self.lots = make_tools(), make_lots()
        self.recs = schedule(self.lots, self.tools, R_SYN_6, seed=7)

    def test_every_lot_gets_every_step_and_invariants_hold(self):
        self.assertEqual(len(self.recs), len(self.lots) * len(R_SYN_6))
        v = validate(self.recs, self.tools, R_SYN_6, self.lots)
        self.assertTrue(v.ok, (v.overlaps[:3], v.order_violations[:3]))

    def test_deterministic_same_seed(self):
        again = schedule(list(reversed(self.lots)), self.tools, R_SYN_6, seed=7)
        self.assertEqual(records_hash(self.recs), records_hash(again))

    def test_v1_equipment_is_pinned_on_matching_step(self):
        tool_type = {t.equipment_id: t.equipment_type for t in self.tools}
        by_lot = {}
        for r in self.recs:
            by_lot.setdefault(r.lot_id, []).append(r)
        for lot in self.lots:
            v1_type = tool_type[lot.v1_equipment_id]
            for r in by_lot[lot.lot_id]:
                if tool_type[r.equipment_id] == v1_type:
                    self.assertEqual(r.equipment_id, lot.v1_equipment_id)
                    self.assertTrue(r.pinned_from_v1)
                else:
                    self.assertFalse(r.pinned_from_v1)

    def test_handler_lots_have_no_pin(self):
        handler_ids = {t.equipment_id for t in self.tools if t.equipment_type == "Wafer Handler"}
        hl = {l.lot_id for l in self.lots if l.v1_equipment_id in handler_ids}
        self.assertTrue(hl)
        self.assertFalse(any(r.pinned_from_v1 for r in self.recs if r.lot_id in hl))

    def test_capacity_keeps_queue_bounded(self):
        # 21 lots per 2h burst must clear each step well within the next burst at these durations.
        max_wait = max((r.start_time - r.queue_entered_at) for r in self.recs)
        self.assertLess(max_wait, timedelta(hours=2))

    def test_repeated_step_type_supported(self):
        steps = (RouteStep(1, "PHOTO", "Photolithography", 12), RouteStep(2, "ETCH", "Etcher", 14),
                 RouteStep(3, "PHOTO", "Photolithography", 12))
        recs = schedule(self.lots, self.tools, steps, seed=1)
        self.assertTrue(validate(recs, self.tools, steps, self.lots).ok)
        self.assertEqual(len(recs), 3 * len(self.lots))

    def test_reordered_route_supported(self):
        steps = tuple(RouteStep(i + 1, s.step_code, s.equipment_type, s.nominal_minutes)
                      for i, s in enumerate(reversed(R_SYN_6)))
        recs = schedule(self.lots, self.tools, steps, seed=1)
        self.assertTrue(validate(recs, self.tools, steps, self.lots).ok)
        first = min((r for r in recs if r.lot_id == 1), key=lambda r: r.step_seq)
        self.assertEqual({t.equipment_id: t.equipment_type for t in self.tools}[first.equipment_id], "Furnace")

    def test_bad_route_rejected(self):
        with self.assertRaises(RouteError):
            schedule(self.lots, self.tools, (RouteStep(2, "X", "Etcher", 5),), seed=1)
        with self.assertRaises(RouteError):
            schedule(self.lots, self.tools, (RouteStep(1, "X", "Laser", 5),), seed=1)


class ValidateDetectsTest(unittest.TestCase):
    def setUp(self):
        self.tools, self.lots = make_tools(), make_lots(n_bursts=2)
        self.recs = schedule(self.lots, self.tools, R_SYN_6, seed=3)

    def _replace(self, i, **kw):
        r = self.recs[i]
        d = r.__dict__.copy()
        d.update(kw)
        out = list(self.recs)
        out[i] = StepRecord(**d)
        return out

    def test_overlap_detected(self):
        a = self.recs[0]
        other = next(r for r in self.recs if r.equipment_id == a.equipment_id and r.lot_id != a.lot_id)
        idx = self.recs.index(other)
        bad = self._replace(idx, queue_entered_at=a.start_time, start_time=a.start_time,
                            end_time=a.start_time + timedelta(minutes=5))
        self.assertTrue(validate(bad, self.tools, R_SYN_6).overlaps)

    def test_type_mismatch_and_order_and_missing_detected(self):
        etch = next(t for t in self.tools if t.equipment_type == "Etcher")
        bad = self._replace(0, equipment_id=etch.equipment_id)  # step 1 is PHOTO
        kinds = {k for _, _, k in validate(bad, self.tools, R_SYN_6).order_violations}
        self.assertIn("equipment_type_mismatch", kinds)
        r1 = self.recs[1]
        bad = self._replace(1, queue_entered_at=self.recs[0].start_time, start_time=self.recs[0].start_time)
        kinds = {k for _, _, k in validate(bad, self.tools, R_SYN_6).order_violations}
        self.assertIn("starts_before_previous_step_ends", kinds)
        self.assertGreater(r1.start_time, self.recs[0].start_time)
        kinds = {k for _, _, k in validate(self.recs[1:], self.tools, R_SYN_6, self.lots).order_violations}
        self.assertIn("incomplete_route", kinds)


class HashAndRouteDefinitionTest(unittest.TestCase):
    """Review A R1-F3 (hash precision) and R1-F4 (route definition check)."""

    def setUp(self):
        self.tools, self.lots = make_tools(), make_lots(n_bursts=1)
        self.recs = schedule(self.lots, self.tools, R_SYN_6, seed=5)

    def test_subsecond_change_alters_hash(self):
        shifted = [StepRecord(**{**r.__dict__, "end_time": r.end_time + timedelta(microseconds=1)})
                   if i == 0 else r for i, r in enumerate(self.recs)]
        self.assertNotEqual(records_hash(self.recs), records_hash(shifted))
        # the legacy (whole-second) hash could not see it — the reported defect
        self.assertEqual(records_hash_legacy(self.recs), records_hash_legacy(shifted))

    def test_hash_is_timezone_representation_independent(self):
        kst = timezone(timedelta(hours=9))
        as_kst = [StepRecord(**{**r.__dict__, "queue_entered_at": r.queue_entered_at.astimezone(kst),
                                "start_time": r.start_time.astimezone(kst), "end_time": r.end_time.astimezone(kst)})
                  for r in self.recs]
        self.assertEqual(records_hash(self.recs), records_hash(as_kst))

    def test_naive_datetime_rejected(self):
        r = self.recs[0]
        naive = [StepRecord(**{**r.__dict__, "start_time": r.start_time.replace(tzinfo=None)})]
        with self.assertRaises(RouteError):
            records_hash(naive)

    def test_route_definition_diff(self):
        want = route_rows(R_SYN_6)
        self.assertEqual(route_definition_diff(want, want), [])
        changed = [dict(s) for s in want]
        changed[2]["nominal_minutes"] = 99
        self.assertTrue(any("nominal_minutes" in d for d in route_definition_diff(changed, want)))
        self.assertTrue(route_definition_diff(want[:-1], want))


if __name__ == "__main__":
    unittest.main()
