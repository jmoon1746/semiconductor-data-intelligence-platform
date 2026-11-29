-- Phase 5b 센서 v2 (ADR-014 Route 단계 기반). v1(sensor_events 계열)은 변경·삭제하지 않는다 — 신규 객체만 만든다.
--
--   streaming/sensor_v2.py ─(Kafka topic sensor-events-v2, key=equipment_code)─▶ sensor_events_v2_kafka
--        ─ sensor_events_v2_kafka_mv ─▶ sensor_events_v2 (Raw, step_seq·dataset_id 포함)
--        ─ sensor_events_v2_dlq_mv   ─▶ sensor_events_v2_dlq
--   sensor_events_v2 ─ sensor_hourly_stats_v2_mv ─▶ sensor_hourly_stats_v2
--
-- v1과 Topic·Consumer Group·테이블이 모두 분리돼 있다. dataset_id = PostgreSQL synthetic_dataset.dataset_id.
-- 롤백: process/sql/rollback_005_sensor_events_v2.sql. 선행 조건: Topic sensor-events-v2 (scripts/kafka_topics.sh apply).

CREATE TABLE IF NOT EXISTS sensor_events_v2
(
    event_time    DateTime64(3, 'UTC'),
    event_id      UInt64,
    dataset_id    UInt32,
    equipment_id  UInt64,
    lot_id        UInt64,
    step_seq      UInt8,
    sensor_name   LowCardinality(String),
    process_state LowCardinality(String),
    value         Float64,
    produced_at   DateTime64(3, 'UTC'),
    ingested_at   DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY (dataset_id, toYYYYMM(event_time))
ORDER BY (dataset_id, equipment_id, sensor_name, event_time);

CREATE TABLE IF NOT EXISTS sensor_events_v2_kafka
(
    event_id      UInt64,
    event_time    DateTime64(3, 'UTC'),
    dataset_id    UInt32,
    equipment_id  UInt64,
    lot_id        UInt64,
    step_seq      UInt8,
    sensor_name   String,
    process_state String,
    value         Float64,
    produced_at   DateTime64(3, 'UTC')
)
ENGINE = Kafka
SETTINGS
    kafka_broker_list = 'kafka:9092',
    kafka_topic_list = 'sensor-events-v2',
    kafka_group_name = 'clickhouse-sensor-v2-sink',
    kafka_format = 'JSONEachRow',
    kafka_num_consumers = 1,
    kafka_max_block_size = 65536,
    kafka_handle_error_mode = 'stream';

CREATE MATERIALIZED VIEW IF NOT EXISTS sensor_events_v2_kafka_mv TO sensor_events_v2
(
    event_time    DateTime64(3, 'UTC'),
    event_id      UInt64,
    dataset_id    UInt32,
    equipment_id  UInt64,
    lot_id        UInt64,
    step_seq      UInt8,
    sensor_name   LowCardinality(String),
    process_state LowCardinality(String),
    value         Float64,
    produced_at   DateTime64(3, 'UTC'),
    ingested_at   DateTime64(3, 'UTC')
)
AS SELECT event_time, event_id, dataset_id, equipment_id, lot_id, step_seq, sensor_name, process_state, value,
          produced_at, now64(3) AS ingested_at
FROM sensor_events_v2_kafka
WHERE length(_error) = 0;

CREATE TABLE IF NOT EXISTS sensor_events_v2_dlq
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

CREATE MATERIALIZED VIEW IF NOT EXISTS sensor_events_v2_dlq_mv TO sensor_events_v2_dlq
(
    topic         LowCardinality(String),
    partition     UInt64,
    offset        UInt64,
    raw_message   String,
    error         String
)
AS SELECT _topic AS topic, _partition AS partition, _offset AS offset, _raw_message AS raw_message, _error AS error
FROM sensor_events_v2_kafka
WHERE length(_error) > 0;

CREATE TABLE IF NOT EXISTS sensor_hourly_stats_v2
(
    dataset_id    UInt32,
    hour          DateTime('UTC'),
    equipment_id  UInt64,
    step_seq      UInt8,
    sensor_name   LowCardinality(String),
    process_state LowCardinality(String),
    n             SimpleAggregateFunction(sum, UInt64),
    sum_value     SimpleAggregateFunction(sum, Float64),
    sum_sq_value  SimpleAggregateFunction(sum, Float64),
    min_value     SimpleAggregateFunction(min, Float64),
    max_value     SimpleAggregateFunction(max, Float64)
)
ENGINE = AggregatingMergeTree
ORDER BY (dataset_id, equipment_id, sensor_name, process_state, step_seq, hour);

CREATE MATERIALIZED VIEW IF NOT EXISTS sensor_hourly_stats_v2_mv TO sensor_hourly_stats_v2 AS
SELECT dataset_id, toStartOfHour(event_time) AS hour, equipment_id, step_seq, sensor_name, process_state,
       count() AS n, sum(value) AS sum_value, sum(value * value) AS sum_sq_value,
       min(value) AS min_value, max(value) AS max_value
FROM sensor_events_v2
GROUP BY dataset_id, hour, equipment_id, step_seq, sensor_name, process_state;
