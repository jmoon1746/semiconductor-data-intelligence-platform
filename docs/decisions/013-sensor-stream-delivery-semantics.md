# ADR-013: Sensor Stream 전달 시맨틱 — At-least-once + 결정적 event_id

- **Status:** Proposed — 구현·장애 실측 완료(2026-11-12), 사용자 확인 대기
- **Date:** 2026-11-12
- **Deciders:** Project author (AI 제안·구현)

## 배경

architecture.md §10에 "Kafka Consumer → ClickHouse 쓰기 경로에서 Exactly-once와 At-least-once 중 무엇을 택할지, 그리고 그것이 Materialized View 정합성에 무슨 의미인지"가 미결로 남아 있었다.

Consumer는 ClickHouse Kafka 엔진 테이블이다(`sensor_events_kafka` → MV → `sensor_events`). ADR-005의 "Analytics Pipeline = 가벼운 Consumer + MV" 방침을 따른다.

## 결정

1. **At-least-once를 받아들인다.**
   - ClickHouse Kafka 엔진은 블록을 테이블에 쓴 뒤 offset을 커밋한다.
   - 쓰기와 커밋 사이에 장애가 나면 같은 메시지가 다시 들어올 수 있다. 유실은 없지만 중복은 생길 수 있다.
2. **모든 이벤트에 결정적 `event_id`를 둔다.**
   - `event_id = cityHash64(equipment_code, sensor_name, event_time)`과 같은 성격의 값을 Generator가 계산한다(Python `stable_hash`).
   - 중복은 `count() − uniqExact(event_id)`로 언제든 측정할 수 있다. 이 값을 운영 불변식으로 감시한다.
3. **중복 제거는 읽는 쪽에서 선택적으로 한다.**
   - Raw `sensor_events`는 `MergeTree` 그대로 둔다. ADR-009가 `ReplacingMergeTree`를 기각한 이유(비동기 Merge로 검증 결과가 시점마다 달라짐)가 여기에도 적용된다.
   - 집계 MV(`sensor_hourly_stats`)는 평균·표준편차라서, 소량의 중복에는 편향이 작다. 정확한 개수가 필요한 지표는 `uniqExact(event_id)`를 쓴다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| Exactly-once (Kafka 트랜잭션 + 트랜잭션 Consumer) | ClickHouse Kafka 엔진은 Kafka 트랜잭션 기반 Exactly-once를 보장하지 않는다. 별도 Consumer 서비스와 2-phase 저장이 필요해 지금 규모에서는 과설계다 |
| At-most-once (커밋 후 쓰기) | 장애 시 유실이 생긴다. Analytics에서 유실은 탐지가 어렵고, 중복은 `event_id`로 측정할 수 있다 |
| `ReplacingMergeTree(event_id)` | 비동기 Merge 전까지 중복이 보이고 `FINAL`이 필요하다(ADR-009와 같은 이유) |
| ClickHouse Insert Deduplication(블록 해시) | 비복제 MergeTree에는 `non_replicated_deduplication_window` 설정이 필요하다. 또 Kafka 엔진의 재전송 블록 경계가 같다는 보장이 없다. 재검토 대상(Follow-up) |

## Trade-off

- **Positive:** 유실이 없고 구현이 단순하다. 중복이 생겨도 정량적으로 측정할 수 있다.
- **Negative / accepted risk:** 장애 직후에는 중복이 남을 수 있다. 집계 MV는 중복을 그대로 반영한다.
- **Follow-up:** `docs/benchmark/2026-11-12-streaming-pipeline.md`의 장애 실측(Consumer 정지·재시작, Broker 재시작)으로 실제 중복·유실 수를 기록한다.

## 재검토 시점

- 장애 실측이나 운영에서 중복률이 0.1%를 넘을 때.
- Consumer를 별도 서비스로 분리할 때(Exactly-once 구현이 가능해짐).
- 집계가 개수 기반(예: 이벤트 수 KPI)으로 바뀔 때.
