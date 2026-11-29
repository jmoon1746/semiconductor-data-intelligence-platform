"""verify() decision logic (pure) + DB invariant views (integration, always rolled back).

    python3 -m unittest process.test_generate_route
The DB tests run only against the local dev PostgreSQL and skip when it is unreachable. They insert fixtures
inside one transaction and ROLLBACK — no committed writes.
"""
import unittest
from datetime import datetime, timedelta, timezone

from process.generate_route import ensure_route, judge
from process.route import (HASH_VERSION, R_SYN_6, ROUTE_CODE, ROUTE_VERSION, StepRecord, records_hash,
                           records_hash_legacy, schedule)
from process.test_route import make_lots, make_tools


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.tools, self.lots = make_tools(), make_lots(n_bursts=1)
        self.recs = schedule(self.lots, self.tools, R_SYN_6, seed=9)
        self.n_lots = len(self.lots)

    def run_judge(self, params=None, db=None, route=(ROUTE_CODE, ROUTE_VERSION), diffs=(), foreign=0,
                  covered=None, row_count=None, overlap=0, order=0):
        db = self.recs if db is None else db
        params = params if params is not None else {"content_hash": records_hash(self.recs),
                                                    "hash_version": HASH_VERSION}
        return judge(params, route, diffs, self.recs, db, foreign, self.n_lots if covered is None else covered,
                     self.n_lots, len(db) if row_count is None else row_count, overlap, order)

    def test_clean_v2_passes(self):
        self.assertTrue(self.run_judge()["ok"])

    def test_legacy_stored_hash_accepted_only_with_full_precision_db_match(self):
        legacy = {"content_hash": records_hash_legacy(self.recs)}
        self.assertTrue(self.run_judge(params=legacy)["ok"])
        bumped = [StepRecord(**{**r.__dict__, "end_time": r.end_time + timedelta(microseconds=1)})
                  if i == 3 else r for i, r in enumerate(self.recs)]
        out = self.run_judge(params=legacy, db=bumped)
        self.assertFalse(out["ok"])                      # sub-second DB corruption is caught
        self.assertTrue(out["stored_hash_match"])         # ...even though the legacy hash still matches

    def test_wrong_stored_hash_fails(self):
        self.assertFalse(self.run_judge(params={"content_hash": "x", "hash_version": HASH_VERSION})["ok"])
        self.assertFalse(self.run_judge(params={"content_hash": "x"})["ok"])

    def test_route_problems_fail(self):
        self.assertFalse(self.run_judge(route=("R-OTHER", 1))["ok"])
        self.assertFalse(self.run_judge(route=None)["ok"])
        self.assertFalse(self.run_judge(diffs=["step 3 nominal_minutes: 99 != 15"])["ok"])
        self.assertFalse(self.run_judge(foreign=1)["ok"])

    def test_coverage_count_and_views_fail(self):
        self.assertFalse(self.run_judge(covered=self.n_lots - 1)["ok"])
        self.assertFalse(self.run_judge(row_count=len(self.recs) + 1)["ok"])
        self.assertFalse(self.run_judge(overlap=1)["ok"])
        self.assertFalse(self.run_judge(order=1)["ok"])


class OrderViolationViewDbTest(unittest.TestCase):
    """Repro fixtures of review A (R1-F1/F2) as an automated test against migration 011."""

    @classmethod
    def setUpClass(cls):
        try:
            from process.db import pg_connect
            cls.conn = pg_connect(readonly=False)
        except Exception as exc:  # noqa: BLE001 — no local DB → skip, never fail the unit suite
            raise unittest.SkipTest(f"local PostgreSQL unavailable: {type(exc).__name__}")
        cur = cls.conn.cursor()
        cur.execute("SELECT 1 FROM schema_migrations WHERE version='011_fix_lot_step_order_violation'")
        if not cur.fetchone():
            cls.conn.close()
            raise unittest.SkipTest("migration 011 not applied")
        cls.conn.rollback()

    @classmethod
    def tearDownClass(cls):
        cls.conn.rollback()
        cls.conn.close()

    def setUp(self):
        self.cur = self.conn.cursor()

    def tearDown(self):
        self.conn.rollback()   # every fixture is discarded

    def _fixture(self):
        cur = self.cur
        # A migrated DB may not have generated the route yet: create it inside this (rolled-back) transaction.
        rid = ensure_route(cur, R_SYN_6)
        cur.execute("SELECT count(*) FROM lot")
        if cur.fetchone()[0] < 3:
            self.skipTest("lot metadata not loaded")
        cur.execute("INSERT INTO synthetic_dataset (dataset_code, dataset_version, kind, storage_location, generator, "
                    "generator_version, route_id) VALUES ('unittest-011', 1, 'lot_step_history', 'test', 'test', '0', "
                    "%s) RETURNING dataset_id", (rid,))
        ds = cur.fetchone()[0]
        cur.execute("SELECT lot_id, recipe_id, start_time FROM lot ORDER BY lot_id LIMIT 3")
        lots = cur.fetchall()
        cur.execute("SELECT step_seq, equipment_type FROM route_step WHERE route_id=%s ORDER BY step_seq", (rid,))
        steps = cur.fetchall()
        cur.execute("SELECT DISTINCT ON (equipment_type) equipment_type, equipment_id FROM equipment "
                    "ORDER BY equipment_type, equipment_id")
        tool = dict(cur.fetchall())
        return rid, ds, lots, steps, tool

    def _insert(self, ds, rid, lot, steps, tool, base, queue_shift=None):
        lot_id, recipe_id, _ = lot
        for seq, ty in steps:
            start = base + (seq - 1) * timedelta(minutes=20)
            queue = start + (queue_shift(seq) if queue_shift else timedelta(0))
            self.cur.execute("INSERT INTO lot_step_history VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,false)",
                             (ds, lot_id, seq, rid, tool[ty], recipe_id, queue, start, start + timedelta(minutes=13)))

    def _violations(self, ds, lot_id=None):
        sql = "SELECT violation, count(*) FROM v_lot_step_order_violation WHERE dataset_id=%s"
        args = [ds]
        if lot_id is not None:
            sql += " AND lot_id=%s"
            args.append(lot_id)
        self.cur.execute(sql + " GROUP BY 1", args)
        return dict(self.cur.fetchall())

    def test_valid_lot_has_no_violation(self):
        rid, ds, lots, steps, tool = self._fixture()
        self._insert(ds, rid, lots[0], steps, tool, lots[0][2])
        self.assertEqual(self._violations(ds, lots[0][0]), {})

    def test_queue_before_previous_end_detected(self):
        rid, ds, lots, steps, tool = self._fixture()
        # step 2 queued 10 min early: before step 1 ends (13 min) although it starts after
        self._insert(ds, rid, lots[0], steps, tool, lots[0][2],
                     queue_shift=lambda s: -timedelta(minutes=10) if s == 2 else timedelta(0))
        self.assertEqual(self._violations(ds, lots[0][0]), {"starts_before_previous_step_ends": 1})

    def test_before_release_detected(self):
        rid, ds, lots, steps, tool = self._fixture()
        self._insert(ds, rid, lots[1], steps, tool, lots[1][2] - timedelta(minutes=30))
        self.assertEqual(self._violations(ds, lots[1][0]), {"before_release": 1})

    def test_missing_lots_detected(self):
        rid, ds, lots, steps, tool = self._fixture()
        self._insert(ds, rid, lots[0], steps, tool, lots[0][2])
        self.cur.execute("SELECT count(*) FROM lot")
        n_lots = self.cur.fetchone()[0]
        self.assertEqual(self._violations(ds).get("lot_missing_from_dataset"), n_lots - 1)

    def test_real_dataset_still_clean(self):
        self.cur.execute("SELECT dataset_id FROM synthetic_dataset WHERE dataset_code='lot_step_history.R-SYN-6' "
                         "AND dataset_version=1")
        row = self.cur.fetchone()
        if not row:
            self.skipTest("route dataset not generated")
        self.assertEqual(self._violations(row[0]), {})


if __name__ == "__main__":
    unittest.main()
