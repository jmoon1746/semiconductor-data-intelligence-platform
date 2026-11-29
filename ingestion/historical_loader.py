"""WM-811K Historical Loader — data/raw/MIR-WM811K/Python/WM811K.pkl -> ClickHouse wafer_map.

설계 근거: docs/decisions/009-historical-loader-reliability.md (ADR-009)
  - Idempotency: 자연키 (lot_code, wafer_index) 사전 존재 확인 후 Skip
  - Recovery: 별도 Checkpoint 없음 — 재실행하면 이미 있는 키는 자동 Skip
  - Failure Handling: Validation / Transformation / Insert 3단계로 분리 기록

실행:
    python3 ingestion/historical_loader.py                # 전체 적재
    python3 ingestion/historical_loader.py --limit 1000    # 앞 1000건만 (테스트용)
    python3 ingestion/historical_loader.py --batch-size 2000
"""
import argparse
import math
import os
import platform
import resource
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import clickhouse_connect
import numpy as np
import pandas as pd
import psutil

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_PKL = REPO_ROOT / "data" / "raw" / "MIR-WM811K" / "Python" / "WM811K.pkl"
ANALYSIS_DIR = REPO_ROOT / "analysis"
BENCHMARK_DIR = REPO_ROOT / "docs" / "benchmark"

VALID_DIE_VALUES = {0, 1, 2}
COLUMNS = ["lot_code", "wafer_index", "wafer_id", "die_grid", "die_count", "failure_pattern"]
UINT8_MAX = 2 ** 8 - 1    # wafer_map.wafer_index
UINT32_MAX = 2 ** 32 - 1  # wafer_map.die_count


def load_env():
    env = {}
    env_path = REPO_ROOT / ".env"
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def is_unlabeled(value) -> bool:
    """docs/domain-model.md '중요 발견': 무라벨은 NaN이 아니라 numpy.ndarray([0,0]) Sentinel."""
    return not isinstance(value, str)


@dataclass
class FailureLog:
    validation: list = field(default_factory=list)
    transformation: list = field(default_factory=list)
    insert: list = field(default_factory=list)

    def total(self):
        return len(self.validation) + len(self.transformation) + len(self.insert)


def _is_positive_integral(value, max_value: int) -> bool:
    """1 <= value <= max_value 인 정수값인가. 원본은 정수를 float64로 저장하므로 7.0은 허용하고,
    bool·NaN·inf·소수(1.5)·범위 초과는 거부한다 — int()가 조용히 자르거나 예외를 던지기 전에 걸러낸다.
    validate_row는 main()의 try 밖에서 호출되므로 어떤 입력에도 예외를 던지지 않아야 한다
    (정수형은 범위만 비교 — 10**30 같은 큰 Python int를 numpy 함수에 넘기지 않는다)."""
    if isinstance(value, (bool, np.bool_)):
        return False
    if isinstance(value, (int, np.integer)):
        return 1 <= value <= max_value
    if isinstance(value, (float, np.floating)):
        v = float(value)
        return math.isfinite(v) and v.is_integer() and 1 <= v <= max_value
    return False


def validate_row(row) -> Optional[str]:
    """구조적으로 깨진 행을 걸러낸다. 문제 없으면 None, 있으면 사유 문자열."""
    lot = row["lotName"]
    if not isinstance(lot, str) or not lot:
        return "lotName이 비어있거나 문자열이 아님"
    if not _is_positive_integral(row["waferIndex"], UINT8_MAX):
        return f"waferIndex 비정상: {row['waferIndex']!r}"
    if not _is_positive_integral(row["dieSize"], UINT32_MAX):
        return f"dieSize 비정상: {row['dieSize']!r}"
    try:
        arr = np.asarray(row["waferMap"])
    except Exception as e:
        return f"waferMap을 배열로 변환 실패: {e}"
    if arr.ndim != 2:
        return f"waferMap이 2차원이 아님: shape={arr.shape}"
    return None


def transform_row(row):
    """검증을 통과한 행을 ClickHouse 컬럼 형태로 변환. 실패 시 예외를 던진다(호출부에서 처리)."""
    lot_code = row["lotName"]
    wafer_index = int(row["waferIndex"])
    wafer_id = f"{lot_code}_{wafer_index}"
    die_grid = np.asarray(row["waferMap"]).astype(int)

    unique_vals = set(np.unique(die_grid).tolist())
    if not unique_vals.issubset(VALID_DIE_VALUES):
        raise ValueError(f"die_grid 값이 {{0,1,2}} 범위를 벗어남: {unique_vals}")

    die_count = int(row["dieSize"])
    failure_type = row["failureType"]
    failure_pattern = None if is_unlabeled(failure_type) else failure_type

    return (lot_code, wafer_index, wafer_id, die_grid.tolist(), die_count, failure_pattern)


def fetch_existing_keys(client) -> set:
    result = client.query("SELECT lot_code, wafer_index FROM wafer_map")
    return {(r[0], r[1]) for r in result.result_rows}


def insert_batch_with_retry(client, batch: list, failures: FailureLog, max_retries=3):
    """배치를 통째로 재시도하고, 그래도 실패하면 행 단위로 격리해서 재시도한다."""
    for attempt in range(max_retries):
        try:
            client.insert("wafer_map", batch, column_names=COLUMNS)
            return len(batch)
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)  # 1s, 2s
                continue
            # 배치 전체 재시도 소진 -> 행 단위로 격리
            inserted = 0
            for row in batch:
                try:
                    client.insert("wafer_map", [row], column_names=COLUMNS)
                    inserted += 1
                except Exception as row_e:
                    failures.insert.append({
                        "lot_code": row[0], "wafer_index": row[1],
                        "reason": f"{type(row_e).__name__}: {row_e}",
                    })
            return inserted
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="앞에서부터 N건만 처리 (테스트용)")
    parser.add_argument("--batch-size", type=int, default=5000)
    args = parser.parse_args()

    if not RAW_PKL.exists():
        raise FileNotFoundError(f"{RAW_PKL} 이 없습니다. data/README.md의 다운로드 방법을 먼저 실행하세요.")

    env = load_env()
    client = clickhouse_connect.get_client(
        host="localhost",
        port=int(env.get("CLICKHOUSE_HTTP_PORT", 8123)),
        username=env["CLICKHOUSE_USER"],
        password=env["CLICKHOUSE_PASSWORD"],
        database=env["CLICKHOUSE_DB"],
    )

    process = psutil.Process(os.getpid())
    t_start = time.perf_counter()
    cpu_t_start = time.process_time()

    print("Loading source pkl...")
    df = pd.read_pickle(RAW_PKL)
    if args.limit:
        df = df.head(args.limit)
    source_total = len(df)
    print(f"Source rows: {source_total:,}")

    print("Fetching existing keys from ClickHouse (Idempotency check)...")
    t_keys = time.perf_counter()
    existing_keys = fetch_existing_keys(client)
    keys_fetch_seconds = time.perf_counter() - t_keys
    print(f"  existing keys: {len(existing_keys):,} ({keys_fetch_seconds:.2f}s)")

    failures = FailureLog()
    skipped_duplicate = 0
    inserted_total = 0
    batch = []
    batch_size = args.batch_size
    n_batches = 0

    def flush():
        nonlocal inserted_total, batch, n_batches
        if not batch:
            return
        n_batches += 1
        n = insert_batch_with_retry(client, batch, failures)
        inserted_total += n
        for row in batch:
            existing_keys.add((row[0], row[1]))
        batch = []

    for idx, row in df.iterrows():
        key_lot = row["lotName"] if isinstance(row["lotName"], str) else None

        reason = validate_row(row)
        if reason is not None:
            # ADR-009 §3: (lot_code, wafer_index 시도값, 사유) — 시도값은 원본 그대로(검증 전이라 int 변환 안 함)
            failures.validation.append({"row_index": int(idx), "lot_code": key_lot,
                                        "wafer_index": row["waferIndex"], "reason": reason})
            continue

        wafer_index_int = int(row["waferIndex"])
        if (key_lot, wafer_index_int) in existing_keys:
            skipped_duplicate += 1
            continue

        try:
            transformed = transform_row(row)
        except Exception as e:
            failures.transformation.append({
                "row_index": int(idx), "lot_code": key_lot, "wafer_index": wafer_index_int,
                "reason": f"{type(e).__name__}: {e}",
            })
            continue

        batch.append(transformed)
        # 배치에 넣는 즉시 키를 등록한다 — flush() 때만 등록하면 같은 배치 안의 중복 키가
        # 두 번 삽입된다(ADR-009 §1 "같은 실행 내 이중 삽입 방지").
        existing_keys.add((key_lot, wafer_index_int))
        if len(batch) >= batch_size:
            flush()
            if n_batches % 10 == 0:
                elapsed = time.perf_counter() - t_start
                print(f"  ... {inserted_total:,} inserted, {skipped_duplicate:,} skipped, {elapsed:.1f}s elapsed")

    flush()

    total_seconds = time.perf_counter() - t_start
    cpu_seconds = time.process_time() - cpu_t_start
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
    cpu_pct_estimate = 100 * cpu_seconds / total_seconds if total_seconds > 0 else 0

    final_count = client.query("SELECT count() FROM wafer_map").result_rows[0][0]
    unique_count = client.query("SELECT uniqExact(lot_code, wafer_index) FROM wafer_map").result_rows[0][0]

    print("\n=== Historical Loader 결과 ===")
    print(f"Source 총 건수: {source_total:,}")
    print(f"신규 삽입: {inserted_total:,}")
    print(f"기존 중복(Skip): {skipped_duplicate:,}")
    print(f"Validation 실패: {len(failures.validation):,}")
    print(f"Transformation 실패: {len(failures.transformation):,}")
    print(f"Insert 실패: {len(failures.insert):,}")
    print(f"ClickHouse 현재 총 Row 수: {final_count:,}")
    print(f"ClickHouse 고유 (lot_code, wafer_index) 수: {unique_count:,}")
    print(f"Batch Size: {batch_size}, Batch 수: {n_batches}")
    print(f"총 소요 시간: {total_seconds:.2f}s")
    print(f"처리량: {source_total / total_seconds:,.0f} rows/sec")
    print(f"Peak Memory (RSS): {peak_rss_mb:.0f} MB")
    print(f"CPU 사용 시간(Process): {cpu_seconds:.2f}s (~{cpu_pct_estimate:.0f}% of 1 core, wall-clock 대비)")

    # --- 리포트 파일 ---
    ANALYSIS_DIR.mkdir(exist_ok=True)
    import csv
    for name, rows in [
        ("historical_load_validation_failures.csv", failures.validation),
        ("historical_load_transformation_failures.csv", failures.transformation),
        ("historical_load_insert_failures.csv", failures.insert),
    ]:
        path = ANALYSIS_DIR / name
        if rows:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=sorted({k for r in rows for k in r.keys()}))
                writer.writeheader()
                writer.writerows(rows)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write("# 실패 없음 (0 rows)\n")

    report = f"""# WM-811K Historical Load Report

자동 생성 — `python3 ingestion/historical_loader.py{' --limit ' + str(args.limit) if args.limit else ''}`

## 실행 환경

- Python {platform.python_version()}, pandas {pd.__version__}, clickhouse-connect
- Platform: {platform.platform()}
- 대상: ClickHouse `wafer_map` (Docker `dip-clickhouse`)

## 결과

| 항목 | 값 |
|---|---|
| Source 총 Wafer 수 | {source_total:,} |
| 신규 삽입 | {inserted_total:,} |
| 기존 중복(Skip, Idempotency) | {skipped_duplicate:,} |
| Validation 실패 | {len(failures.validation):,} |
| Transformation 실패 | {len(failures.transformation):,} |
| Insert 실패 | {len(failures.insert):,} |
| ClickHouse 총 Row 수 (적재 후) | {final_count:,} |
| ClickHouse 고유 (lot_code, wafer_index) 수 | {unique_count:,} |
| 중복 여부 | {"없음 (Row 수 == 고유 키 수)" if final_count == unique_count else "⚠ 중복 존재"} |

## Benchmark

| 지표 | 값 |
|---|---|
| Batch Size | {batch_size} |
| Batch 수 | {n_batches} |
| 총 소요 시간 | {total_seconds:.2f}s |
| 처리량 | {source_total / total_seconds:,.0f} rows/sec |
| Peak Memory (RSS) | {peak_rss_mb:.0f} MB |
| CPU 사용 시간 | {cpu_seconds:.2f}s (~{cpu_pct_estimate:.0f}% of 1 core) |
| Idempotency 키 조회 시간 | {keys_fetch_seconds:.2f}s |
| Retry / Error Count | insert 재시도는 배치당 최대 3회, 최종 Insert 실패 {len(failures.insert)}건 |

## 실패 상세

- `analysis/historical_load_validation_failures.csv`
- `analysis/historical_load_transformation_failures.csv`
- `analysis/historical_load_insert_failures.csv`
"""
    (ANALYSIS_DIR / "historical_load_report.md").write_text(report)
    print(f"\nReport: {ANALYSIS_DIR / 'historical_load_report.md'}")


if __name__ == "__main__":
    main()
