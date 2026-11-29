### Analytics Layer — MV 정합성, Join 전략, Dashboard 쿼리 — 2026-11-12

**질문:**
1. Phase 4 MV 연쇄(`wafer_yield` → `wafer_yield_enriched` → `yield_daily` / `defect_pareto_daily`, `sensor_events` → `sensor_hourly_stats`)는 원본과 합계가 정확히 맞는가?
2. architecture.md §8의 Cross-store 조회 방식(조회 시 Dictionary vs 쓰기 시점 비정규화)과 사전 집계는 지연·읽는 양이 얼마나 다른가?
3. Dashboard 전체 패널 쿼리는 얼마나 걸리는가?

**환경:**
- ClickHouse 24.8.14.39(Docker), PostgreSQL 17(Docker), Grafana 11.2.0 + grafana-clickhouse-datasource 4.4.0.
- 데이터: `wafer_map` 811,457행, `sensor_events` 3,448,426행.
- PostgreSQL Metadata는 서버 설정 XML Dictionary로 캐시한다(`clickhouse/dictionaries/pg_metadata_dictionary.xml`).
  - `lot_dict` 46,293건, `equipment_dict` 21건.
  - 자격증명은 환경변수(from_env)로 넣었다.

**방법:**
- 정합성: Migration `004_analytics_layer.sql`은 테이블과 MV를 모두 만든 뒤 각 사슬의 맨 앞(`wafer_yield`, `sensor_hourly_stats`)만 백필한다. 그다음 각 층의 웨이퍼 수와 Pass/Fail Die 합계를 비교했다.
- Join 전략: `python3 analytics/benchmark_join_strategies.py --runs 5`.
  - 질의는 "장비별 일별 Die Yield(전체 기간)", 결과는 3,867행이다.
  - 네 경로의 결과가 같은지 확인하고, 지연 중앙값과 서버 `read_rows` / `read_bytes`를 비교했다(Warm).
- Dashboard: `python3 grafana/build_dashboard.py --verify`로 Grafana `/api/ds/query`를 거쳐 데이터 패널 10개의 쿼리를 모두 실행했다(3회).

**결과 — MV 정합성:**

| 층 | 웨이퍼 | Pass Die | Fail Die |
|---|---|---|---|
| `wafer_yield` | 811,457 | 1,393,453,681 | 100,437,508 |
| `wafer_yield_enriched` | 811,457 | 1,393,453,681 | 100,437,508 |
| `yield_daily` | 811,457 | 1,393,453,681 | 100,437,508 |
| `defect_pareto_daily` | 811,457 | 1,393,453,681 | 100,437,508 |

- `lot_dict`에 없는 lot_code(비정규화 실패): 0행.
- `sensor_hourly_stats`의 n 합계 3,448,426 = `sensor_events` 행 수.
- 전체 Die Yield 93.28%는 Phase 2 원본 분석(`analysis/yield_analysis_report.md`)의 값과 같다.

**결과 — Join 전략(같은 결과, 5회 중앙값):**

| 경로 | 지연 | 읽은 행 | 읽은 양 |
|---|---|---|---|
| A. 원본 `wafer_map` + 조회 시 dictGet | 657 ms | 811,457 | 2,229 MB |
| B. `wafer_yield`(사전 집계) + 조회 시 dictGet | 20 ms | 811,457 | 20 MB |
| C. `wafer_yield_enriched`(쓰기 시점 비정규화) | 8.1 ms | 811,457 | 14.6 MB |
| D. `yield_daily`(일별 Rollup) | 4.2 ms | 7,659 | 0.2 MB |

**결과 — Dashboard:** 데이터 패널 10개(ClickHouse 7, PostgreSQL 3) 쿼리 전체가 0.26~0.34초 걸렸다(Python 기동 포함, 3회). 모든 패널이 행을 반환했다.

**해석:**
- 가장 큰 효과는 Join 방식이 아니라 **사전 집계**에서 나왔다. die_grid를 매번 펼치지 않는 것만으로 33배(A→B) 빨라졌다.
- 그 위에서 쓰기 시점 비정규화는 조회 시 Dictionary보다 2.5배(B→C), 일별 Rollup은 다시 2배(C→D) 빠르다.
- architecture.md §8 결정은 **혼합**으로 확정한다.
  - Dashboard·AI Insight가 읽는 집계는 쓰기 시점 비정규화와 Rollup으로 한다(C·D).
  - 탐색 쿼리와 Metadata가 바뀔 수 있는 조회는 Dictionary로 한다(B). Metadata 변경은 LIFETIME 300~600초 안에 반영된다.
- 비정규화된 값(제품·장비·날짜)은 쓰는 시점의 Metadata로 고정된다. Lot 배정이 바뀌면 다시 계산해야 한다(재백필).

**Follow-up:**
- Cold Cache 측정은 캐시를 비울 권한이 필요하다(미측정).
- Metadata 변경 시 재백필 절차를 runbook에 기록했다.
