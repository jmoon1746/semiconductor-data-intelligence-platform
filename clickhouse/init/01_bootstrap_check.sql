-- Phase 1: docker-entrypoint-initdb.d 초기화 메커니즘이 실제로 동작하는지 확인하기 위한 최소 스크립트.
-- 실제 Analytics Schema(sensor_events, wafer_map, yield_daily 등, docs/data-model.md 참고)는
-- 이후 Phase(Streaming Pipeline, Analytics Layer)에서 별도로 추가한다.
--
-- 실측으로 발견한 버그: docker-entrypoint-initdb.d가 .sql 파일을 실행할 때 --database를 명시하지
-- 않으면 CLICKHOUSE_DB(dip)가 아니라 "default" DB에 테이블이 생긴다 (scripts/migrate.sh도 같은
-- 문제가 있었음 -> 수정됨). .env의 CLICKHOUSE_DB 값과 아래 USE 문이 항상 일치해야 한다.
USE dip;

CREATE TABLE IF NOT EXISTS _bootstrap_check
(
    checked_at DateTime DEFAULT now(),
    note       String
) ENGINE = MergeTree
ORDER BY checked_at;

INSERT INTO _bootstrap_check (note)
VALUES ('data-intelligence-platform: ClickHouse init script executed');
