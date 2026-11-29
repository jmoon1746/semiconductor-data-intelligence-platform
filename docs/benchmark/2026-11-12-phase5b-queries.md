# Benchmark — Phase 5b 쿼리 기준선과 시나리오 집계 필터 (2026-11-12)

Phase 6(Hardening)의 첫 측정이다. 병목이라 할 쿼리는 없었고, 폐기된 시나리오를 쿼리에서 미리 걸러 시나리오 집계가 31% 빨라졌다.

- **환경:** 로컬 Docker(PostgreSQL 17, ClickHouse 24.8), Apple Silicon. 읽기 전용 쿼리만 실행했다.
- **방법:** 각 쿼리를 3~7회 실행한 중앙값(클라이언트 왕복 시간 포함). 캐시를 비우지 않았다.
- **데이터 규모:** `lot_step_history` 277,758행, `wafer_yield` 811,457행, 시나리오 12개(폐기 4개 포함), `synthetic_yield_effect` 44,463행.

## 기준선

| 쿼리 | 저장소 | 중앙값 |
|---|---|---|
| `v_lot_step_equipment_overlap` (데이터셋 1) | PostgreSQL | 241 ms |
| `v_lot_step_order_violation` (데이터셋 1) | PostgreSQL | 1,111 ms |
| 2025-01 Lot 단계 조회(분석 입력) | PostgreSQL | 98 ms |
| `wafer_yield_scenario` 한 시나리오 합계 | ClickHouse | 33 ms |
| `wafer_yield_scenario` 불변식 검사(전체) | ClickHouse | 332 ms |
| 쿼리 008(센서 v2 이상 점수) | ClickHouse | 113 ms |

- 가장 느린 것은 순서 위반 검증 뷰(1.1초)다. Route를 생성하거나 검증할 때 한 번 도는 쿼리라 지금은 손대지 않았다.

## 변경: 폐기 시나리오를 쿼리에서 제외

분석 스크립트(`scenario_totals`)가 폐기된 격리 시나리오 4개까지 집계한 뒤 Python에서 버리고 있었다. `WHERE scenario_id NOT IN (...)`를 쿼리에 넣었다.

| 쿼리 | 전 | 후 | 변화 |
|---|---|---|---|
| 시나리오별 전체 합계(영향 Lot 수 포함) | 1,639 ms | 1,131 ms | −31% |
| 시나리오별 2025-01 합계 | 342 ms | 253 ms | −26% |

- 남는 8개 시나리오의 결과 행은 전후가 같다(행 단위 대조).
- 분석 산출물 수치는 바뀌지 않았다.

## 해석과 한계

- `wafer_yield_scenario`는 "시나리오 × 모든 웨이퍼" 뷰라서 집계 비용이 시나리오 수에 비례한다(12개일 때 약 970만 행).
- 시나리오가 수십 개로 늘면 뷰 전체 집계는 느려진다. 그때는 시나리오를 지정해 읽거나, 영향받은 웨이퍼만 더하는 집계 테이블이 필요하다. 지금은 필요하지 않아 만들지 않았다.
- 단일 머신, 단일 사용자 측정이다. 동시 부하와 콜드 캐시는 재지 않았다.
