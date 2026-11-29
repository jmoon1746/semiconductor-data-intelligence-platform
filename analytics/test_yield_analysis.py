"""analytics/yield_analysis.py 순수 함수 테스트 — DB 없이 실행한다.

실행: python3 -B -m unittest discover -s analytics -p "test_*.py" -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yield_analysis as ya  # noqa: E402


def row(pattern, wafers, pass_dies, fail_dies):
    return {"pattern": pattern, "wafers": wafers, "pass_dies": pass_dies, "fail_dies": fail_dies}


class TestCountDies(unittest.TestCase):
    def test_counts_pass_and_fail_ignoring_no_die(self):
        self.assertEqual(ya.count_dies([[0, 1, 1], [2, 1, 0], [0, 2, 0]]), (3, 2))

    def test_empty_and_all_no_die(self):
        self.assertEqual(ya.count_dies([]), (0, 0))
        self.assertEqual(ya.count_dies([[0, 0]]), (0, 0))


class TestExcessLossPareto(unittest.TestCase):
    def test_baseline_and_ranking_by_excess_dies_not_wafer_count(self):
        rows = [
            row("none", 100, 900, 100),          # baseline fail rate 10%
            row("A", 50, 400, 600),              # dies 1000, excess 600-100 = 500
            row("B", 500, 1700, 300),            # dies 2000, excess 300-200 = 100 (more wafers, less loss)
            row("(unlabeled)", 9999, 1, 1),      # ignored
        ]
        baseline, pareto = ya.compute_excess_loss_pareto(rows)
        self.assertAlmostEqual(baseline, 0.10)
        self.assertEqual([p.pattern for p in pareto], ["A", "B"])
        self.assertAlmostEqual(pareto[0].excess_fail_dies, 500)
        self.assertAlmostEqual(pareto[1].excess_fail_dies, 100)
        self.assertAlmostEqual(pareto[0].share_of_excess, 500 / 600)
        self.assertAlmostEqual(pareto[1].cumulative_share, 1.0)

    def test_pattern_better_than_baseline_has_negative_excess_and_no_share(self):
        rows = [row("none", 10, 90, 10), row("A", 1, 50, 50), row("Good", 1, 99, 1)]
        _, pareto = ya.compute_excess_loss_pareto(rows)
        good = next(p for p in pareto if p.pattern == "Good")
        self.assertLess(good.excess_fail_dies, 0)
        self.assertIsNone(good.share_of_excess)
        self.assertIsNone(good.cumulative_share)
        self.assertEqual(pareto[-1].pattern, "Good")  # sorted by excess, descending

    def test_missing_or_empty_baseline_rejected(self):
        with self.assertRaises(ValueError):
            ya.compute_excess_loss_pareto([row("A", 1, 1, 1)])
        with self.assertRaises(ValueError):
            ya.compute_excess_loss_pareto([row("none", 1, 0, 0), row("A", 1, 1, 1)])

    def test_pattern_with_zero_dies_skipped(self):
        _, pareto = ya.compute_excess_loss_pareto([row("none", 1, 9, 1), row("Z", 1, 0, 0)])
        self.assertEqual(pareto, [])


def band(pattern, size_band, wafers, pass_dies, fail_dies):
    return {"pattern": pattern, "size_band": size_band, "wafers": wafers,
            "pass_dies": pass_dies, "fail_dies": fail_dies}


class TestStratifiedExcess(unittest.TestCase):
    def test_size_confounding_is_removed(self):
        # 'none': small chips fail 20%, big chips fail 5%; most 'none' wafers are small.
        # Pattern BIG lives only on big chips and fails 10% -> worse than its own band (5%),
        # but would look BETTER than a pooled baseline (~18.6%).
        rows = [
            band("none", "small", 90, 7200, 1800),     # 20%
            band("none", "big", 10, 950, 50),          # 5%
            band("BIG", "big", 10, 900, 100),          # 10% vs 5% -> +50
            band("(unlabeled)", "big", 99, 1, 1),
        ]
        rates, out = ya.compute_stratified_excess(rows)
        self.assertAlmostEqual(rates["small"], 0.20)
        self.assertAlmostEqual(rates["big"], 0.05)
        (big,) = out
        self.assertAlmostEqual(big.excess_fail_dies, 50)
        self.assertAlmostEqual(big.share_of_excess, 1.0)

        pooled = [{"pattern": "none", "wafers": 100, "pass_dies": 8150, "fail_dies": 1850},
                  {"pattern": "BIG", "wafers": 10, "pass_dies": 900, "fail_dies": 100}]
        _, global_pareto = ya.compute_excess_loss_pareto(pooled)
        self.assertLess(global_pareto[0].excess_fail_dies, 0)  # the pooled baseline hides the loss

    def test_band_without_baseline_is_not_guessed(self):
        rows = [band("none", "small", 1, 90, 10), band("A", "small", 1, 80, 20), band("A", "huge", 1, 50, 50)]
        _, (a,) = ya.compute_stratified_excess(rows)
        self.assertAlmostEqual(a.excess_fail_dies, 20 - 0.1 * 100)
        self.assertEqual(a.unmatched_dies, 100)
        self.assertEqual((a.wafers, a.dies, a.fail_dies), (2, 200, 70))

    def test_missing_baseline_rejected(self):
        with self.assertRaises(ValueError):
            ya.compute_stratified_excess([band("A", "small", 1, 1, 1)])


class TestPct(unittest.TestCase):
    def test_formatting(self):
        self.assertEqual(ya.pct(0.93276), "93.3%")
        self.assertEqual(ya.pct(0.93276, 2), "93.28%")
        self.assertEqual(ya.pct(None), "-")
        self.assertEqual(ya.pct(float("nan")), "-")


if __name__ == "__main__":
    unittest.main()
