# WM-811K Historical Load Report

자동 생성 — `python3 ingestion/historical_loader.py`

## 실행 환경

- Python 3.9.6, pandas 2.3.3, clickhouse-connect
- Platform: macOS-26.5-arm64-arm-64bit
- 대상: ClickHouse `wafer_map` (Docker `dip-clickhouse`)

## 결과

| 항목 | 값 |
|---|---|
| Source 총 Wafer 수 | 811,457 |
| 신규 삽입 | 0 |
| 기존 중복(Skip, Idempotency) | 811,457 |
| Validation 실패 | 0 |
| Transformation 실패 | 0 |
| Insert 실패 | 0 |
| ClickHouse 총 Row 수 (적재 후) | 811,457 |
| ClickHouse 고유 (lot_code, wafer_index) 수 | 811,457 |
| 중복 여부 | 없음 (Row 수 == 고유 키 수) |

## Benchmark

| 지표 | 값 |
|---|---|
| Batch Size | 5000 |
| Batch 수 | 0 |
| 총 소요 시간 | 29.43s |
| 처리량 | 27,576 rows/sec |
| Peak Memory (RSS) | 3580 MB |
| CPU 사용 시간 | 29.37s (~100% of 1 core) |
| Idempotency 키 조회 시간 | 0.36s |
| Retry / Error Count | insert 재시도는 배치당 최대 3회, 최종 Insert 실패 0건 |

## 실패 상세

- `analysis/historical_load_validation_failures.csv`
- `analysis/historical_load_transformation_failures.csv`
- `analysis/historical_load_insert_failures.csv`
