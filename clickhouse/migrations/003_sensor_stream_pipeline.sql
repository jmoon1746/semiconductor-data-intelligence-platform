-- Phase 3 Streaming 경로 (ADR-011 Sensor Event Model, ADR-013 전달 시맨틱, ADR-005 MV 기반 Pipeline).
--
--   Sensor Generator ─(Kafka topic sensor-events, key=equipment_code)─▶ sensor_events_kafka (Kafka 엔진, Consumer)
--        ─ sensor_events_kafka_mv ─▶ sensor_events (MergeTree, Raw)
--        ─ sensor_events_dlq_mv   ─▶ sensor_events_dlq (파싱 실패 메시지 원문 보관)
--
-- 서버 시간대는 UTC다(2026-11-12 확인). 시각 열은 모두 UTC로 해석한다.

-- 1) Raw 테이블 보강. 002에서 만든 sensor_events는 이 시점에 비어 있었다(0 rows 확인 후 적용).
ALTER TABLE sensor_events
    ADD COLUMN IF NOT EXISTS event_id      UInt64                  AFTER event_time,
    ADD COLUMN IF NOT EXISTS process_state LowCardinality(String)  AFTER sensor_name,
    ADD COLUMN IF NOT EXISTS produced_at   DateTime64(3, 'UTC')    AFTER value,
    ADD COLUMN IF NOT EXISTS ingested_at   DateTime64(3, 'UTC') DEFAULT now64(3) AFTER produced_at;

-- 2) Kafka Consumer. At-least-once(ADR-013): 블록을 쓴 뒤 offset을 커밋한다.
--    kafka_handle_error_mode='stream': 형식이 깨진 메시지가 Consumer를 멈추지 않고 _error/_raw_message로 흘러간다.
CREATE TABLE IF NOT EXISTS sensor_events_kafka
(
    event_id      UInt64,
    event_time    DateTime64(3, 'UTC'),
    equipment_id  UInt64,
    lot_id        Nullable(UInt64),
    sensor_name   String,
    process_state String,
    value         Float64,
    produced_at   DateTime64(3, 'UTC')
)
ENGINE = Kafka
SETTINGS
    kafka_broker_list = 'kafka:9092',
    kafka_topic_list = 'sensor-events',
    kafka_group_name = 'clickhouse-sensor-sink',
    kafka_format = 'JSONEachRow',
    kafka_num_consumers = 1,
    kafka_max_block_size = 65536,
    kafka_handle_error_mode = 'stream';

-- 3) 정상 메시지 → Raw 테이블. ingested_at은 ClickHouse가 행을 만든 시각(End-to-end 지연 = ingested_at - produced_at).
CREATE MATERIALIZED VIEW IF NOT EXISTS sensor_events_kafka_mv TO sensor_events
(
    event_time    DateTime64(3),
    event_id      UInt64,
    equipment_id  UInt64,
    lot_id        Nullable(UInt64),
    sensor_name   LowCardinality(String),
    process_state LowCardinality(String),
    value         Float64,
    produced_at   DateTime64(3, 'UTC'),
    ingested_at   DateTime64(3, 'UTC')
)
AS SELECT
    event_time,
    event_id,
    equipment_id,
    lot_id,
    sensor_name,
    process_state,
    value,
    produced_at,
    now64(3) AS ingested_at
FROM sensor_events_kafka
WHERE length(_error) = 0;

-- 4) Dead-letter: 파싱 실패 메시지는 버리지 않고 원문과 위치를 남긴다.
CREATE TABLE IF NOT EXISTS sensor_events_dlq
(
    received_at   DateTime64(3, 'UTC') DEFAULT now64(3),
    topic         LowCardinality(String),
    partition     UInt64,
    offset        UInt64,
    raw_message   String,
    error         String
)
ENGINE = MergeTree
ORDER BY (topic, partition, offset);

CREATE MATERIALIZED VIEW IF NOT EXISTS sensor_events_dlq_mv TO sensor_events_dlq
(
    topic         LowCardinality(String),
    partition     UInt64,
    offset        UInt64,
    raw_message   String,
    error         String
)
AS SELECT
    _topic AS topic,
    _partition AS partition,
    _offset AS offset,
    _raw_message AS raw_message,
    _error AS error
FROM sensor_events_kafka
WHERE length(_error) > 0;
