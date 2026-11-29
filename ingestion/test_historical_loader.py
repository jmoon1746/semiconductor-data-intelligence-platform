"""Unit tests for ingestion/historical_loader.py — DB·원본 pkl·.env 없이 실행한다.

계약 근거:
  - docs/decisions/009-historical-loader-reliability.md (ADR-009): 자연키 Idempotency,
    Validation / Transformation / Insert 3단계 행 단위 실패 기록, 같은 실행 내 이중 삽입 방지.
  - docs/data-dictionary.md: waferIndex는 정수값(float64로 저장, 실측 1~25) -> wafer_index UInt8,
    dieSize는 정수값(실측 3~48,099) -> die_count UInt32, 무라벨은 [0,0] Sentinel -> NULL.

실행:
    python3 -B -m unittest discover -s ingestion -p "test_*.py" -v
"""
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import historical_loader as hl  # noqa: E402

SENTINEL = np.array([0, 0], dtype=np.uint64)


def make_row(**overrides):
    row = {
        "lotName": "lot1",
        "waferIndex": 1.0,
        "dieSize": 1683.0,
        "waferMap": np.array([[0, 1, 1], [1, 2, 1], [0, 1, 0]], dtype=np.uint8),
        "failureType": "Center",
    }
    row.update(overrides)
    return row


class TestIsUnlabeled(unittest.TestCase):
    def test_label_string_is_labeled(self):
        self.assertFalse(hl.is_unlabeled("Center"))
        self.assertFalse(hl.is_unlabeled("none"))  # WM-811K의 실제 라벨 'none'(결함 없음)은 무라벨이 아니다

    def test_sentinel_is_unlabeled(self):
        self.assertTrue(hl.is_unlabeled(SENTINEL))

    def test_non_string_values_are_treated_as_unlabeled(self):
        # 현재 동작 고정(characterization). data-dictionary는 "문자열이 아니면 NULL",
        # ADR-009 §3은 "Sentinel 판별이 예상 못 한 타입을 만나면 Transformation 실패"라고
        # 서로 다르게 적고 있다 — 어느 쪽이 맞는지는 사람이 결정할 사항이라 동작을 바꾸지 않고,
        # 바뀌면 이 테스트가 드러내도록 한다.
        for value in (None, float("nan"), 3):
            with self.subTest(value=value):
                self.assertTrue(hl.is_unlabeled(value))


class TestValidateRow(unittest.TestCase):
    def assert_rejected(self, **overrides):
        self.assertIsNotNone(hl.validate_row(make_row(**overrides)), overrides)

    def test_valid_rows_pass(self):
        self.assertIsNone(hl.validate_row(make_row()))
        self.assertIsNone(hl.validate_row(make_row(waferIndex=25.0, dieSize=48099.0)))
        self.assertIsNone(hl.validate_row(make_row(waferIndex=np.float64(7.0), dieSize=np.int64(3))))
        self.assertIsNone(hl.validate_row(make_row(waferIndex=255.0)))  # UInt8 상한
        self.assertIsNone(hl.validate_row(make_row(failureType=SENTINEL)))

    def test_lot_name_must_be_non_empty_string(self):
        self.assert_rejected(lotName="")
        self.assert_rejected(lotName=None)
        self.assert_rejected(lotName=123)

    def test_wafer_index_non_positive_rejected(self):
        self.assert_rejected(waferIndex=0.0)
        self.assert_rejected(waferIndex=-1.0)

    def test_wafer_index_nan_or_inf_rejected(self):
        # 현재: NaN/inf가 `<= 0` 비교를 통과해 Validation을 빠져나간다.
        self.assert_rejected(waferIndex=float("nan"))
        self.assert_rejected(waferIndex=float("inf"))

    def test_wafer_index_must_be_integral(self):
        # 현재: 1.5가 통과하고 transform/main의 int()가 1로 잘라 다른 웨이퍼의 자연키가 된다.
        self.assert_rejected(waferIndex=1.5)

    def test_wafer_index_bool_rejected(self):
        # bool은 int의 하위 타입이라 True가 waferIndex 1로 통과한다.
        self.assert_rejected(waferIndex=True)

    def test_wafer_index_above_uint8_rejected(self):
        # wafer_index 컬럼은 UInt8 — 범위를 넘는 값은 Insert 단계가 아니라 Validation에서 걸러야 한다.
        self.assert_rejected(waferIndex=256.0)

    def test_die_size_must_be_positive_finite_integral(self):
        self.assert_rejected(dieSize=0.0)
        self.assert_rejected(dieSize=float("nan"))
        self.assert_rejected(dieSize=1.5)  # 현재: die_count 1로 조용히 잘린다

    def test_wafer_map_must_be_2d(self):
        self.assert_rejected(waferMap=np.array([0, 1, 2]))

    def test_python_int_inputs_including_huge_values(self):
        # Codex R1-F5: 10**30 같은 큰 Python int가 np.isfinite에서 TypeError를 던져
        # (validate_row는 main()의 try 밖) 적재 전체가 중단되던 회귀. 예외 없이 거부해야 한다.
        self.assertIsNone(hl.validate_row(make_row(waferIndex=25, dieSize=3)))
        for value in (256, 10 ** 30, 10 ** 400, -10 ** 30):
            with self.subTest(value=str(value)[:12]):
                self.assert_rejected(waferIndex=value)
        self.assert_rejected(dieSize=10 ** 30)
        self.assert_rejected(dieSize=2 ** 32)

    def test_never_raises_on_unexpected_types(self):
        # validate_row는 main()의 try 밖에서 호출된다 — 어떤 값이 와도 예외 대신 사유 문자열을 돌려줘야 한다.
        odd = ["1", None, b"1", [1], 1 + 0j, np.float32("nan"), np.uint64(2 ** 64 - 1), np.int8(-1), -0.0]
        for value in odd:
            for field in ("waferIndex", "dieSize"):
                with self.subTest(field=field, value=repr(value)[:20]):
                    self.assert_rejected(**{field: value})
        self.assertIsNone(hl.validate_row(make_row(waferIndex=np.float32(3.0), dieSize=np.float16(7.0))))


class TestTransformRow(unittest.TestCase):
    def test_columns_in_clickhouse_order(self):
        lot, idx, wafer_id, grid, die_count, pattern = hl.transform_row(make_row(waferIndex=7.0))
        self.assertEqual((lot, idx, wafer_id, die_count, pattern), ("lot1", 7, "lot1_7", 1683, "Center"))
        self.assertEqual(grid, [[0, 1, 1], [1, 2, 1], [0, 1, 0]])
        self.assertIsInstance(idx, int)
        self.assertTrue(all(isinstance(v, int) for r in grid for v in r))

    def test_sentinel_becomes_null(self):
        self.assertIsNone(hl.transform_row(make_row(failureType=SENTINEL))[5])

    def test_die_value_outside_encoding_raises(self):
        with self.assertRaises(ValueError):
            hl.transform_row(make_row(waferMap=np.array([[0, 3]], dtype=np.uint8)))


class FakeInsertClient:
    """client.insert 호출을 기록한다. fail_plan[i]가 'fail'이면 저장 없이 예외,
    'commit_then_fail'이면 저장한 뒤 예외(서버는 커밋했지만 응답이 유실된 경우)."""

    def __init__(self, fail_plan=(), bad_keys=()):
        self.fail_plan = list(fail_plan)
        self.bad_keys = set(bad_keys)
        self.stored = []
        self.calls = 0

    def insert(self, table, data, column_names):
        self.calls += 1
        assert table == "wafer_map" and column_names == hl.COLUMNS
        if any((r[0], r[1]) in self.bad_keys for r in data):
            raise RuntimeError("bad row")
        plan = self.fail_plan.pop(0) if self.fail_plan else "ok"
        if plan == "fail":
            raise ConnectionError("network")
        self.stored.extend(data)
        if plan == "commit_then_fail":
            raise TimeoutError("response lost")


def make_batch(*indices):
    return [hl.transform_row(make_row(waferIndex=float(i))) for i in indices]


@mock.patch.object(hl.time, "sleep", lambda s: None)
class TestInsertBatchWithRetry(unittest.TestCase):
    def test_first_attempt_success(self):
        client, failures = FakeInsertClient(), hl.FailureLog()
        self.assertEqual(hl.insert_batch_with_retry(client, make_batch(1, 2, 3), failures), 3)
        self.assertEqual((client.calls, len(client.stored), failures.total()), (1, 3, 0))

    def test_transient_failures_then_success(self):
        client, failures = FakeInsertClient(["fail", "fail"]), hl.FailureLog()
        self.assertEqual(hl.insert_batch_with_retry(client, make_batch(1, 2, 3), failures), 3)
        self.assertEqual((client.calls, len(client.stored)), (3, 3))

    def test_bad_row_isolated_after_batch_retries(self):
        client = FakeInsertClient(bad_keys={("lot1", 2)})
        failures = hl.FailureLog()
        inserted = hl.insert_batch_with_retry(client, make_batch(1, 2, 3), failures)
        self.assertEqual(inserted, 2)
        self.assertEqual(sorted(r[1] for r in client.stored), [1, 3])
        self.assertEqual([(f["lot_code"], f["wafer_index"]) for f in failures.insert], [("lot1", 2)])

    @unittest.expectedFailure
    def test_retry_after_committed_but_unacknowledged_insert_does_not_duplicate(self):
        # 알려진 공백(수정하지 않음): 서버가 배치를 커밋했는데 클라이언트가 응답을 못 받으면
        # 재시도가 같은 행을 다시 넣는다(Mock 재현: 3행 -> 6행). ADR-009 §1의 "같은 실행 내
        # 이중 삽입 방지"는 flush 이후 in-memory set만 다루고 이 경우를 다루지 않는다.
        # 수정하려면 재시도 전에 ClickHouse에서 해당 키를 다시 조회해야 하는데, 그 SQL은 DB 없이
        # 검증할 수 없어 이번 범위에서 고치지 않는다. 고쳐지면 이 테스트가 unexpected success로 알린다.
        client, failures = FakeInsertClient(["commit_then_fail"]), hl.FailureLog()
        hl.insert_batch_with_retry(client, make_batch(1, 2, 3), failures)
        keys = [(r[0], r[1]) for r in client.stored]
        self.assertEqual(len(keys), len(set(keys)))


class FakeQueryResult:
    def __init__(self, rows):
        self.result_rows = rows


class FakeLoaderClient(FakeInsertClient):
    def __init__(self, existing=(), bad_keys=()):
        super().__init__(bad_keys=bad_keys)
        self.existing = list(existing)

    def query(self, sql):
        rows = self.existing + [(r[0], r[1]) for r in self.stored]
        if sql.startswith("SELECT lot_code, wafer_index"):
            return FakeQueryResult(list(self.existing))
        if sql.startswith("SELECT count()"):
            return FakeQueryResult([(len(rows),)])
        if "uniqExact" in sql:
            return FakeQueryResult([(len(set(rows)),)])
        raise AssertionError(f"unexpected query: {sql}")


class TestMainRowHandling(unittest.TestCase):
    """main()의 행 처리 경로를 Mock으로 실행한다: pkl·ClickHouse·.env 대신 가짜 객체,
    리포트는 임시 디렉터리로. 실제 DB/파일은 건드리지 않는다."""

    def run_main(self, df, existing=(), bad_keys=(), batch_size=None, with_files=False):
        client = FakeLoaderClient(existing, bad_keys)
        argv = ["historical_loader.py"] + (["--batch-size", str(batch_size)] if batch_size else [])
        with tempfile.TemporaryDirectory() as tmp:
            fake_pkl = Path(tmp) / "WM811K.pkl"
            fake_pkl.write_bytes(b"")
            analysis = Path(tmp) / "analysis"
            with mock.patch.object(hl, "RAW_PKL", fake_pkl), \
                    mock.patch.object(hl, "ANALYSIS_DIR", analysis), \
                    mock.patch.object(hl, "load_env", lambda: {"CLICKHOUSE_USER": "u", "CLICKHOUSE_PASSWORD": "p",
                                                               "CLICKHOUSE_DB": "d"}), \
                    mock.patch.object(hl.clickhouse_connect, "get_client", lambda **kw: client), \
                    mock.patch.object(hl.pd, "read_pickle", lambda path: df), \
                    mock.patch.object(hl.time, "sleep", lambda s: None), \
                    mock.patch.object(sys, "argv", argv), \
                    mock.patch("builtins.print"):
                hl.main()
                report = (analysis / "historical_load_report.md").read_text()
                files = {p.name: p.read_text() for p in analysis.iterdir()}
        return (client, report, files) if with_files else (client, report)

    @staticmethod
    def frame(rows):
        return pd.DataFrame(rows, columns=["lotName", "waferIndex", "dieSize", "waferMap", "failureType"])

    def test_loads_valid_rows_and_skips_existing_keys(self):
        grid = np.zeros((2, 2), dtype=np.uint8)
        df = self.frame([
            ["lot1", 1.0, 4.0, grid, "Center"],
            ["lot1", 2.0, 4.0, grid, SENTINEL],
            ["lot2", 1.0, 4.0, grid, "none"],
        ])
        client, report = self.run_main(df, existing=[("lot1", 1)])
        self.assertEqual(sorted((r[0], r[1]) for r in client.stored), [("lot1", 2), ("lot2", 1)])
        self.assertEqual([r[5] for r in sorted(client.stored)], [None, "none"])
        self.assertIn("| 기존 중복(Skip, Idempotency) | 1 |", report)
        self.assertIn("| Validation 실패 | 0 |", report)

    def test_nan_wafer_index_is_recorded_as_validation_failure_not_a_crash(self):
        # 현재: validate_row가 NaN을 통과시키고, main()의 int(row["waferIndex"])가 try 밖에서
        # ValueError를 던져 적재 전체가 중단된다. ADR-009 §3은 행 단위로 기록하고 계속 진행.
        grid = np.zeros((2, 2), dtype=np.uint8)
        df = self.frame([
            ["lot1", 1.0, 4.0, grid, "Center"],
            ["lot1", math.nan, 4.0, grid, "Center"],
            ["lot1", 3.0, 4.0, grid, "Center"],
        ])
        client, report = self.run_main(df)
        self.assertEqual(sorted(r[1] for r in client.stored), [1, 3])
        self.assertIn("| Validation 실패 | 1 |", report)

    def test_validation_failure_record_has_lot_attempted_wafer_index_and_reason(self):
        # Codex R2-F2: ADR-009 §3 — validation_failures에 (lot_code, wafer_index 시도값, 사유) 기록.
        import csv
        import io
        grid = np.zeros((2, 2), dtype=np.uint8)
        df = self.frame([["lot1", 1.0, 4.0, grid, "Center"], ["lot7", 1.5, 4.0, grid, "Center"]])
        _, _, files = self.run_main(df, with_files=True)
        records = list(csv.DictReader(io.StringIO(files["historical_load_validation_failures.csv"])))
        self.assertEqual(len(records), 1)
        self.assertTrue({"lot_code", "wafer_index", "reason"} <= set(records[0]), records[0].keys())
        self.assertEqual((records[0]["lot_code"], records[0]["wafer_index"]), ("lot7", "1.5"))
        self.assertIn("waferIndex", records[0]["reason"])

    def test_duplicate_source_key_in_same_batch_inserted_once(self):
        # Codex R1-F1: existing_keys가 flush() 때만 갱신돼 같은 배치 안의 중복 키가 두 번 저장되던 공백.
        grid = np.zeros((2, 2), dtype=np.uint8)
        df = self.frame([["lot1", 1.0, 4.0, grid, "Center"], ["lot1", 1.0, 4.0, grid, "Center"]])
        client, report = self.run_main(df)
        self.assertEqual([(r[0], r[1]) for r in client.stored], [("lot1", 1)])
        self.assertIn("| 기존 중복(Skip, Idempotency) | 1 |", report)

    def test_duplicate_source_key_across_flushes_inserted_once(self):
        grid = np.zeros((2, 2), dtype=np.uint8)
        df = self.frame([["lot1", 1.0, 4.0, grid, "Center"], ["lot1", 1.0, 4.0, grid, "Center"]])
        client, _ = self.run_main(df, batch_size=1)
        self.assertEqual([(r[0], r[1]) for r in client.stored], [("lot1", 1)])

    def test_transformation_and_insert_failures_are_recorded_and_loading_continues(self):
        # Codex R1-F4: main() 경로에서 Transformation/Insert 실패가 행 단위 CSV로 기록되고
        # 뒤의 정상 행은 계속 적재되는지(ADR-009 §3).
        grid = np.zeros((2, 2), dtype=np.uint8)
        bad_grid = np.array([[0, 3], [1, 1]], dtype=np.uint8)  # {0,1,2} 밖 -> Transformation 실패
        df = self.frame([
            ["lot1", 1.0, 4.0, grid, "Center"],
            ["lot1", 2.0, 4.0, bad_grid, "Center"],
            ["lot1", 3.0, 4.0, grid, "Center"],   # Fake client가 이 키의 Insert를 거부
            ["lot1", 4.0, 4.0, grid, "Center"],
        ])
        client, report, files = self.run_main(df, bad_keys={("lot1", 3)}, with_files=True)
        self.assertEqual(sorted(r[1] for r in client.stored), [1, 4])
        self.assertIn("| Transformation 실패 | 1 |", report)
        self.assertIn("| Insert 실패 | 1 |", report)
        transformation = files["historical_load_transformation_failures.csv"].splitlines()
        insert = files["historical_load_insert_failures.csv"].splitlines()
        self.assertEqual(len(transformation), 2)  # header + 1 row
        self.assertIn(",2,", transformation[1] + ",")
        self.assertEqual(len(insert), 2)
        self.assertTrue(insert[1].startswith("lot1,") and ",3," in insert[1] + ",")
        self.assertTrue(files["historical_load_validation_failures.csv"].startswith("# 실패 없음"))


if __name__ == "__main__":
    unittest.main()
