-- docs/data-dictionary.md 기준 (SSOT). 전부 Synthetic — Kafka Streaming Pipeline(roadmap Phase 3)에서 실제로 채워진다.
-- 지금은 스키마만 생성한다 (Kafka Consumer는 이번 Phase 범위 밖).
CREATE TABLE IF NOT EXISTS sensor_events
(
    event_time      DateTime64(3),
    equipment_id    UInt64,
    lot_id          Nullable(UInt64),
    sensor_name     LowCardinality(String),
    value           Float64
) ENGINE = MergeTree
PARTITION BY toYYYYMM(event_time)
ORDER BY (equipment_id, sensor_name, event_time);
