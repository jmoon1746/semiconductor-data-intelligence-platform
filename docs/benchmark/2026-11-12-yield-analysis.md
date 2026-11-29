### Wafer/Lot Yield · Defect Pattern 분석 쿼리 — 2026-11-12

**질문:** Phase 2의 마지막 항목인 첫 Analytics 쿼리(Lot별 Yield, Defect Pattern 분포)를 ClickHouse `wafer_map` 전체(811,457장)에 대해 실행하면 얼마나 걸리고, 얼마나 읽는가? 또한 Yield 분모(`die_count`)를 그대로 신뢰할 수 있는가?

**환경:**
- MacBook (Apple Silicon, arm64), Docker Desktop, ClickHouse 24.8.14.39(Docker `dip-clickhouse`)
- 클라이언트: Python 3.9.6, clickhouse-connect, **읽기 전용 세션(`readonly=1`)**
- 데이터: `wafer_map` 811,457 rows(Historical Loader로 기적재), `die_grid`는 `Array(Array(UInt8))`

**방법:**
- 쿼리: `analytics/queries/001~006_*.sql`. 각 쿼리는 `die_grid`를 펼쳐(`arrayFlatten`) 웨이퍼별 Pass(1)/Fail(2) Die를 센 뒤 집계한다.
- 지연시간: 각 쿼리를 같은 세션에서 연속 5회 실행해 min/median/max를 쟀다(Warm).
  - Cold 측정(캐시 비우기)은 `SYSTEM DROP … CACHE` 권한이 필요해 읽기 전용 세션으로는 하지 않았다 — **미측정**.
- 정합성 검증: Pass+Fail Die 수가 `die_count`와 같은지 전수 비교. 해시 순서로 고른 2,000장은 Python에서 `die_grid`를 직접 다시 세어 SQL 결과와 대조했다.
- 전체 실행: `python3 analytics/yield_analysis.py`(쿼리 6개 + 검증 표본), 산출물 `analysis/yield_*`.

**결과:**

| 쿼리 | min | median | max | read_rows | read_bytes |
|---|---|---|---|---|---|
| 001 Wafer Yield 요약 | 0.549s | 0.576s | 0.596s | 811,457 | 2,232 MB |
| 002 Wafer Yield 분포 | 0.523s | 0.539s | 0.553s | 811,457 | 2,215 MB |
| 003 Lot Yield 분포 | 0.523s | 0.537s | 0.547s | 811,457 | 2,230 MB |
| 004 하위 Lot 20 | 0.541s | 0.561s | 0.585s | 811,457 | 2,230 MB |
| 005 Pattern별 Yield | 0.550s | 0.562s | 0.606s | 811,457 | 2,216 MB |
| 006 Pattern×Die 수 구간 | 0.540s | 0.548s | 0.598s | 811,457 | 2,216 MB |

- 전체 실행(쿼리 6개 + 2,000장 검증 표본) 약 5초.
- 정합성: Pass+Fail = `die_count`인 웨이퍼 **811,457 / 811,457**, 검증 표본 불일치 **0건**. Retry·Error 0.

**해석:**
- 811K 웨이퍼 전체 Yield 집계가 1초 안에 끝나므로, 지금 규모의 탐색 분석에는 사전 집계가 필요 없다.
- 그러나 모든 쿼리가 매번 `die_grid` 원본 약 2.2GB를 다시 읽고 펼친다. 시간은 대부분 이 반복 계산에 쓰인다.
- Dashboard처럼 같은 집계를 자주 읽는 용도에는 비효율적이다.
- Die 수 분모를 신뢰할 수 있음을 전수로 확인했으므로, 이후 Yield 지표의 분모는 `die_count`를 그대로 쓸 수 있다.

**Follow-up:**
- Phase 4 Analytics Layer(ADR-005): 웨이퍼별 `pass_dies`/`fail_dies`를 한 번만 계산해 두는 집계 테이블·Materialized View를 두면, 위 쿼리들은 `die_grid`를 읽지 않게 된다. 이후 Before/After를 재측정한다.
- Cold Cache 측정은 쓰기 권한이 있는 관리 세션에서 별도로 수행한다(승인 필요).
