# Factory Metadata Generation Report

자동 생성 — `python3 ingestion/generate_factory_metadata.py` (ADR-010 v4)

## 실행 환경
- Python 3.9.6, Platform: macOS-26.5-arm64-arm-64bit

## 결과

| 항목 | 값 |
|---|---|
| Source Lot 수 (ClickHouse 실측) | 46,293 |
| PostgreSQL `lot` 총 Row 수 | 46,293 |
| Product | 11 |
| Recipe | 22 |
| Equipment | 21 |
| 가장 부하 큰 Equipment Queue | 2,329 lots (53.2% 가동률, 상한 100%) |

## Benchmark

| 지표 | 값 |
|---|---|
| ClickHouse 조회 시간 | 0.06s |
| 총 소요 시간 | 1.41s |
| 처리량 | 32,789 lots/sec |
| Peak Memory (RSS) | 77 MB |
| Batch Size | 5000 |
