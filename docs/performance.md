# Performance

Status: **측정 계획 + 진행 현황 요약.** 이 문서는 "무엇을 언제 측정할지" 계획과 완료된 Benchmark의 요약만 담는다 — **실제 숫자, 재현 방법, 템플릿은 [`docs/benchmark/`](benchmark/)에 있다.** 모든 Benchmark 항목은 숫자뿐 아니라 측정 방법을 반드시 포함해야 한다 — 재현 가능한 방법이 없는 Benchmark는 엔지니어링 근거가 아니라 마케팅 주장이다.

## 완료된 Benchmark

| 날짜 | 이름 | 요약 |
|---|---|---|
| 2026-08-17 | [WM-811K Profiling](benchmark/2026-08-17-wm811k-profiling.md) | 811,457건 pkl 로딩+집계 = 5.69s, 142,573 rows/sec, Peak Memory 3.3GB |
| 2026-08-17 | [Historical Loader Full Load](benchmark/2026-08-17-historical-loader.md) | 811,457건 ClickHouse 적재 185.29s(4,379 rows/sec), 재실행 Idempotency 실증, 실패 0건 |
| 2026-08-30 | [Factory Metadata Generator](benchmark/2026-08-30-factory-metadata.md) | 46,293 Lot 결정적 배정, Equipment 시간 겹침 0건(전수 검사), 최대 가동률 53.2%, 재실행 Idempotency 확인 |
| 2026-11-12 | [Streaming Pipeline](benchmark/2026-11-12-streaming-pipeline.md) | 2025-01 2,946,240건 50,464 events/s, 유실·중복 0, E2E p50 1.02s / p95 1.85s. Consumer 정지·Broker 재시작(Producer 분리 후) 유실 0. Producer 동거 구성의 원천 유실(68,054건) 발견·수정 |
| 2026-11-12 | [Analytics Layer · Join 전략 · Dashboard](benchmark/2026-11-12-analytics-layer.md) | MV 층별 합계 정확 일치. 장비별 일별 Yield 657 → 20 → 8.1 → 4.2 ms(원본+dictGet → 사전 집계 → 비정규화 → Rollup). Dashboard 패널 10개 쿼리 0.26~0.34s |
| 2026-11-12 | [Yield · Defect Pattern 분석 쿼리](benchmark/2026-11-12-yield-analysis.md) | 811,457장 전체 Yield 집계 쿼리 6종 각 0.52~0.61s(Warm, median), 쿼리당 `die_grid` 약 2.2GB 재스캔 → Phase 4 사전 집계 근거. Cold 미측정 |

## Phase별 계획된 Benchmark

### Phase 2 — Historical Data Load
- [x] WM-811K 전체를 ClickHouse에 적재하는 시간 (rows/sec, Wall clock) — 완료, [`benchmark/2026-08-17-historical-loader.md`](benchmark/2026-08-17-historical-loader.md)
- [~] Query Latency: 전체 데이터셋 기준 Lot별 Yield 집계 — Warm 완료([`benchmark/2026-11-12-yield-analysis.md`](benchmark/2026-11-12-yield-analysis.md)), Cold 미측정(캐시 초기화 권한 필요)

### Phase 3 — Streaming
- [x] End-to-end Latency — p50 1.02s / p95 1.85s / max 2.50s(백필 부하), [`benchmark/2026-11-12-streaming-pipeline.md`](benchmark/2026-11-12-streaming-pipeline.md)
- [~] Consumer 처리량 상한 — 백로그 95,040건을 11초 안에 소비(정밀 상한은 미측정)
- [~] 장애 동작 — Consumer 정지·재개, Broker 재시작, 깨진 메시지는 실측했다. 소비 도중 Sink 재시작은 재현 실패

### Phase 4 — Cross-store 쿼리
- [x] Dictionary 조회 vs 쓰기 시점 비정규화 vs Rollup — 같은 쿼리를 모든 방식으로 측정, [`benchmark/2026-11-12-analytics-layer.md`](benchmark/2026-11-12-analytics-layer.md)
- [~] Grafana Dashboard 로딩 — 패널 쿼리 전체 0.26~0.34s(API 경유). 브라우저 렌더링 시간은 미측정

### Phase 6 — Hardening
- Phase 2~4 Benchmark에서 가장 약한 숫자로 드러난 지점에 대한 Before/After 튜닝
- PostgreSQL: `lot`/`equipment_configuration`에 대한 주요 쿼리의 `EXPLAIN ANALYZE`, Index 효과

## Non-goal

통제되고 재현 가능한 환경 없이 "X가 Y보다 몇 배 빠르다" 식의 마케팅성 주장을 만들지 않습니다. ClickHouse vs. PostgreSQL, ClickHouse vs. TimescaleDB 숫자를 이 문서에 실을 때는 그 환경이 `docker-compose` + 문서화된 스크립트로 재현 가능해야 하며, 일회성 수동 실행이어서는 안 됩니다.

## Phase 5b 쿼리 기준선 (2026-11-12)

- 병목은 없었다. 가장 느린 쿼리는 Route 순서 검증 뷰로 1.1초다.
- 시나리오 집계는 폐기 시나리오를 쿼리에서 제외해 1,639 ms → 1,131 ms(−31%)가 됐다. 결과는 같다.
- 시나리오 뷰의 집계 비용은 시나리오 수에 비례한다. 상세: [`benchmark/2026-11-12-phase5b-queries.md`](benchmark/2026-11-12-phase5b-queries.md).
