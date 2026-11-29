# ADR-001: Core Technology Stack

- **Status:** Proposed
- **Date:** 2026-08-08
- **Deciders:** Project author (AI-assisted proposal — `docs/ai-collaboration.md`의 2026-08-08 항목 참고)

## 배경

이 프로젝트는 다음을 근거와 함께 보여줄 수 있는 플랫폼이 필요합니다: 관계형 Metadata 모델링, 대용량 Time-series/Event 저장, Streaming Ingestion, 시각화 — 동시에 1인이 약 1년 동안, 우선은 로컬 머신에서 만들고 운영할 수 있어야 합니다 (`CLAUDE.md` 참고 — Cloud 비용 발생은 승인 필요).

## 결정

- Metadata(Equipment, Product, Recipe, Lot, Configuration)에 **PostgreSQL**
- Sensor Event, Wafer/Yield/Defect Analytics에 **ClickHouse**
- Synthetic Sensor Generator와 ClickHouse 사이의 Streaming Transport로 **Kafka**
- 시각화/서빙에 **Grafana**

## 대안

| 옵션 | 기각 이유 |
|---|---|
| PostgreSQL 하나로 전부 처리 (TimescaleDB 확장 포함) | 두 번째 Database 자체를 피할 수 있고 정당한 단순 대안입니다 — **완전히 기각하지 않고 유보**: 이 프로젝트는 ClickHouse가 이긴다고 가정하지 않고 Phase 2/4에서 ClickHouse vs. TimescaleDB를 의도적으로 Benchmark합니다. 그 데이터가 나오면 이 ADR은 대체될 수 있습니다. |
| Kafka 없이 Producer가 ClickHouse에 직접 쓰기 | 현재의 단일 Generator Topology에서는 더 단순하지만, 실제 Fab 규모(다수의 장비 Producer)에서 중요한 Decoupling/Replay/Backpressure 패턴을 보여줄 기회를 포기합니다. 현재 스코프에서는 실제 Over-engineering 리스크로 받아들이되, 숨기지 않고 명시적으로 추적합니다 (`architecture.md` §5). |
| PostgreSQL 대신 MySQL | 기존 PostgreSQL/EDB 운영 경험을 쌓는다는, Metadata 계층 선택의 핵심 목적을 살리지 못하기 때문에 기각. |
| Metadata에 MongoDB / Document Store | Equipment/Product/Recipe/Lot 관계는 본질적으로 관계형입니다(Foreign Key, 무결성 제약이 정확성에 중요함) — Document 모델은 결국 Application 코드에서 Join을 재구현하게 됩니다. |
| Sensor 데이터에 ClickHouse 대신 Prometheus + Grafana | Prometheus는 제한된 Retention/Cardinality를 가정한 운영 지표용으로 만들어졌지, 제조 차원(Lot, Recipe)과 Join하는 장기 보관·고카디널리티 분석 쿼리용이 아닙니다. |

## Trade-off

- **Positive:** 이 Stack은 업계에서 실제로 쓰이는 Fab Analytics 아키텍처(OLTP Metadata + OLAP Time-series + Streaming Transport)와 깔끔하게 대응되며, 이는 면접 서사에 직접적으로 도움이 됩니다.
- **Negative / accepted risk:** 4개 서비스(Postgres, ClickHouse, Kafka, Grafana)를 혼자 운영하는 건 단일 Database 대비 의미 있게 더 큰 운영 부담입니다. 이는 의도적으로 받아들인 것입니다 — 그 운영 부담 자체가 배우고 문서화하려는 대상의 일부입니다 (`runbook.md`).
- **Negative / accepted risk:** ClickHouse와 Kafka 모두 작성자에게 처음 다루는 기술입니다(`CLAUDE.md`의 Learning Mode 참고) — 제대로 배우면서 진행하는 만큼 초기 Phase는 로드맵이 암시하는 것보다 느리게 진행될 것으로 예상합니다.
- **Follow-up:** ClickHouse vs. TimescaleDB Benchmark(Phase 2), Streaming Pipeline이 실제로 동작하면(Phase 3) Kafka-vs-직접쓰기 정당화 재검토.

## 재검토 시점

- Phase 2의 TimescaleDB Benchmark가 이 데이터 규모에서 ClickHouse와 비슷한 성능을 보이면 — 이미 내린 선택을 방어하지 않고 "왜 ClickHouse인가"를 정직하게 다시 엽니다.
- Phase 3에서 Kafka의 운영 부담이 구체적인 두 번째 Consumer Use Case 없이 개발 시간을 지배하게 되면 — 숨기지 않고 실제 발견으로 문서화합니다.
