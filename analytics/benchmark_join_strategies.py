"""Phase 4 Join 전략 Benchmark (architecture.md §8) — 읽기 전용.

같은 질문 "장비별 일별 Die Yield(전체 기간)"를 네 가지 경로로 계산해 결과가 같은지 확인하고 지연·읽은 양을 잰다.

  A. raw + 조회 시 Dictionary : wafer_map의 die_grid를 매번 펼치고, dictGet으로 날짜·장비를 붙인다
  B. 사전 집계 + 조회 시 Dictionary : wafer_yield(웨이퍼별 Pass/Fail)에 dictGet
  C. 쓰기 시점 비정규화 : wafer_yield_enriched(날짜·장비가 이미 들어 있음)
  D. 일별 Rollup : yield_daily(SummingMergeTree)

    python3 analytics/benchmark_join_strategies.py [--runs 5]
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yield_analysis import get_readonly_client  # noqa: E402

QUERIES = {
    "A_raw_dictget": """
        SELECT toDate(dictGet('lot_dict', 'start_time', tuple(lot_code))) AS d,
               dictGet('lot_dict', 'equipment_id', tuple(lot_code)) AS e,
               sum(p) AS pass_dies, sum(f) AS fail_dies
        FROM (SELECT lot_code, countEqual(arrayFlatten(die_grid), 1) AS p,
                     countEqual(arrayFlatten(die_grid), 2) AS f FROM wafer_map)
        GROUP BY d, e ORDER BY d, e""",
    "B_wafer_yield_dictget": """
        SELECT toDate(dictGet('lot_dict', 'start_time', tuple(lot_code))) AS d,
               dictGet('lot_dict', 'equipment_id', tuple(lot_code)) AS e,
               sum(pass_dies) AS pass_dies, sum(fail_dies) AS fail_dies
        FROM wafer_yield GROUP BY d, e ORDER BY d, e""",
    "C_enriched_write_time": """
        SELECT lot_date AS d, equipment_id AS e, sum(pass_dies) AS pass_dies, sum(fail_dies) AS fail_dies
        FROM wafer_yield_enriched GROUP BY d, e ORDER BY d, e""",
    "D_yield_daily_rollup": """
        SELECT date AS d, equipment_id AS e, sum(pass_dies) AS pass_dies, sum(fail_dies) AS fail_dies
        FROM yield_daily GROUP BY d, e ORDER BY d, e""",
}


def run(client, runs: int) -> dict:
    results, reference = {}, None
    for name, sql in QUERIES.items():
        times, summary, rows = [], {}, None
        for _ in range(runs):
            t0 = time.perf_counter()
            r = client.query(sql)
            times.append(time.perf_counter() - t0)
            summary, rows = r.summary, r.result_rows
        if reference is None:
            reference = rows
        results[name] = {
            "median_s": round(statistics.median(times), 4), "min_s": round(min(times), 4),
            "max_s": round(max(times), 4), "read_rows": int(summary.get("read_rows", 0)),
            "read_mb": round(int(summary.get("read_bytes", 0)) / 1e6, 1),
            "result_rows": len(rows), "same_result_as_A": rows == reference,
        }
    return results


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=5)
    args = p.parse_args()
    out = run(get_readonly_client(), args.runs)
    print(json.dumps(out, indent=2))
    return 0 if all(v["same_result_as_A"] for v in out.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
