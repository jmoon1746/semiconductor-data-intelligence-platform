-- 005_sensor_events_v2 롤백(ClickHouse). 005가 만든 v2 객체만 제거한다. v1 sensor_events 계열은 건드리지 않는다.
-- 주의: v2 센서 데이터가 사라진다. 실행 전 사용자 승인 필요(파괴적 작업). 006(Synthetic 수율)이 있으면 먼저 롤백.
-- 순서: Consumer(MV/Kafka) → 집계 → Raw. 마지막에 schema_migrations 기록 삭제.
DROP VIEW IF EXISTS sensor_events_v2_kafka_mv;
DROP VIEW IF EXISTS sensor_events_v2_dlq_mv;
DROP TABLE IF EXISTS sensor_events_v2_kafka;
DROP VIEW IF EXISTS sensor_hourly_stats_v2_mv;
DROP TABLE IF EXISTS sensor_hourly_stats_v2;
DROP TABLE IF EXISTS sensor_events_v2_dlq;
DROP TABLE IF EXISTS sensor_events_v2;
ALTER TABLE schema_migrations DELETE WHERE version = '005_sensor_events_v2';
