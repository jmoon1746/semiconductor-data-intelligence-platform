"""insight/ 단위 테스트 — DB·네트워크·유료 API 없이 실행한다.

실행: python3 -B -m unittest discover -s insight -p "test_*.py" -v
"""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import providers as pv  # noqa: E402
import validate as va  # noqa: E402

CONTEXT = {
    "scope": "equipment_health_review",
    "window_start": "2025-01-06T00:00:00+00:00", "window_end": "2025-02-03T00:00:00+00:00",
    "notes": [],
    "evidence": [
        {"evidence_id": "E-SA-001", "type": "sensor_anomaly", "metric": "sensor_trend.chamber_pressure",
         "equipment": "ETCH-02", "window": "2025-01-10T08:00Z..2025-01-11T02:00Z",
         "value": "mean_shift, 18 flagged hours, peak |z|=8.8 (up) vs trailing 7-day baseline"},
        {"evidence_id": "E-YF-ETCH-02", "type": "yield_fleet_adjusted", "metric": "yield_daily.die_yield",
         "equipment": "ETCH-02", "window": "w", "value": "90.0% -> 90.5%, fleet-adjusted +0.30%p",
         "fleet_adjusted_pp": 0.30},
        {"evidence_id": "E-YF-DEPO-01", "type": "yield_fleet_adjusted", "metric": "yield_daily.die_yield",
         "equipment": "DEPO-01", "window": "w", "value": "92% -> 88%, fleet-adjusted -3.10%p",
         "fleet_adjusted_pp": -3.10},
        {"evidence_id": "E-SA-002", "type": "sensor_anomaly", "metric": "sensor_trend.chamber_temperature",
         "equipment": "DEPO-01", "window": "x", "value": "mean_shift, 4 flagged hours, peak |z|=6.9 (up)"},
        {"evidence_id": "E-DP-1", "type": "defect_pareto", "metric": "defect_pareto_daily.fail_dies",
         "equipment": "ALL", "window": "w", "value": "rank 1: Edge-Ring"},
    ],
}


def cand(text="Possible contributing factor: pressure drift on ETCH-02", ids=("E-SA-001",), check="Check logs."):
    return {"candidate_cause": text, "evidence_ids": list(ids), "suggested_check": check}


class TestLint(unittest.TestCase):
    def test_forbidden_causal_language(self):
        for bad in ("The root cause is pressure", "Yield fell because of drift", "caused by the chamber",
                    "due to drift", "This is the cause", "압력이 원인입니다", "드리프트 때문에 하락"):
            with self.subTest(bad=bad):
                self.assertTrue(va.lint(bad))

    def test_candidate_language_allowed(self):
        for ok in ("Possible contributing factor: drift", "candidate cause: pressure drift",
                   "Candidate causes require verification", "원인 후보: 압력 변화", "candidate_cause"):
            with self.subTest(ok=ok):
                self.assertEqual(va.lint(ok), [])


class TestFinalize(unittest.TestCase):
    def test_unknown_evidence_and_causal_text_are_rejected(self):
        draft = {"summary_text": "Two candidates.", "candidates": [
            cand(), cand(ids=("E-SA-001", "E-NOPE")), cand(text="Root cause is pressure"), cand(ids=())]}
        record, rejected = va.finalize(draft, CONTEXT)
        self.assertEqual((len(record["candidates"]), rejected), (1, 3))
        self.assertFalse(record["insufficient_data"])

    def test_evidence_values_come_from_context_not_provider(self):
        draft = {"summary_text": "s", "candidates": [dict(cand(), evidence=[{"value": "made-up 99%"}])]}
        record, _ = va.finalize(draft, CONTEXT)
        self.assertEqual(record["candidates"][0]["evidence"], [CONTEXT["evidence"][0]])

    def test_confidence_rules_and_fixed_verification(self):
        draft = {"summary_text": "s", "candidates": [
            cand(ids=("E-DP-1",)),                                  # low
            cand(ids=("E-SA-001", "E-YF-ETCH-02")),                 # sensor + no yield drop -> medium
            cand(ids=("E-SA-002", "E-YF-DEPO-01")),                 # sensor + yield drop same equipment -> high
            dict(cand(ids=("E-SA-001",)), confidence="high", verification_needed=False),  # model fields ignored
        ]}
        record, _ = va.finalize(draft, CONTEXT)
        self.assertEqual([c["confidence"] for c in record["candidates"]], ["high", "medium", "medium", "low"])
        self.assertEqual([c["rank"] for c in record["candidates"]], [1, 2, 3, 4])
        self.assertTrue(all(c["verification_needed"] is True for c in record["candidates"]))

    def test_no_candidates_means_insufficient_data(self):
        record, rejected = va.finalize({"summary_text": "Nothing supported.", "candidates": []}, CONTEXT)
        self.assertEqual((record["candidates"], record["insufficient_data"], rejected), ([], True, 0))

    def test_causal_summary_is_replaced(self):
        record, _ = va.finalize({"summary_text": "Yield dropped because of pressure.", "candidates": []}, CONTEXT)
        self.assertEqual(record["summary_text"], va.SAFE_SUMMARY)


class TestOfflineProvider(unittest.TestCase):
    def test_one_candidate_per_sensor_anomaly_and_all_pass_validation(self):
        draft = pv.OfflineRuleProvider().draft(CONTEXT)
        record, rejected = va.finalize(draft, CONTEXT)
        self.assertEqual((len(record["candidates"]), rejected), (2, 0))
        self.assertEqual(record["candidates"][0]["confidence"], "high")      # DEPO-01: sensor + yield drop
        self.assertEqual(va.lint(record["summary_text"]), [])


class FakeClient:
    def __init__(self, response):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))
        self._response = response

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def response(stop_reason="end_turn", text='{"summary_text": "s", "candidates": []}', model="claude-opus-5-5"):
    return SimpleNamespace(stop_reason=stop_reason, stop_details=None, model=model,
                           content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)])


class TestClaudeProvider(unittest.TestCase):
    def test_refuses_without_paid_api_flag_and_never_builds_client(self):
        with self.assertRaises(pv.PaidApiNotAllowed):
            pv.ClaudeProvider().draft(CONTEXT)

    def test_request_shape(self):
        client = FakeClient(response())
        draft = pv.ClaudeProvider(allow_paid_api=True, client=client).draft(CONTEXT)
        self.assertEqual(draft, {"summary_text": "s", "candidates": []})
        (kw,) = client.calls
        self.assertEqual(kw["model"], "claude-opus-5-5")
        self.assertEqual(kw["output_config"]["format"]["schema"], pv.DRAFT_SCHEMA)
        self.assertEqual(kw["fallbacks"], "default")
        self.assertNotIn("thinking", kw)                      # Opus 5.5: thinking은 항상 켜짐, 비활성화 불가
        self.assertNotIn("temperature", kw)
        self.assertEqual(json.loads(kw["messages"][0]["content"])["evidence"][0]["evidence_id"], "E-SA-001")

    def test_refusal_and_truncation_raise(self):
        for stop in ("refusal", "max_tokens"):
            with self.subTest(stop=stop):
                with self.assertRaises(RuntimeError):
                    pv.ClaudeProvider(allow_paid_api=True, client=FakeClient(response(stop))).draft(CONTEXT)

    def test_records_model_that_actually_answered(self):
        provider = pv.ClaudeProvider(allow_paid_api=True, client=FakeClient(response(model="claude-opus-4-8")))
        provider.draft(CONTEXT)
        self.assertEqual(provider.model_id, "claude-opus-4-8")


if __name__ == "__main__":
    unittest.main()
