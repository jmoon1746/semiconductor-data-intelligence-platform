-- Phase 4 Analytics Layer (ADR-005 Materialized View 기반, architecture.md §6·§8).
--
--   wafer_map ─ wafer_yield_mv ─▶ wafer_yield            (웨이퍼별 Pass/Fail Die — die_grid 재스캔 제거)
--             ─ wafer_yield_enriched_mv ─▶ wafer_yield_enriched   (쓰기 시점 비정규화: lot_dict로 날짜·제품·장비 부여)
--             ─ yield_daily_mv ─▶ yield_daily              (일 × 제품 × 장비, SummingMergeTree)
--             ─ defect_pareto_daily_mv ─▶ defect_pareto_daily (일 × 제품 × 장비 × Pattern)
--   sensor_events ─ sensor_hourly_stats_mv ─▶ sensor_hourly_stats (장비 × 센서 × 상태 × 시간, 평균·표준편차용 합계)
--
-- Yield 정의(docs/domain-model.md): Pass Die / (Pass + Fail Die). 비율은 저장하지 않고 합계만 저장한다
-- (비율을 합치면 틀린다 — 조회할 때 sum(pass_dies) / sum(pass_dies + fail_dies)로 계산).
-- 날짜는 Synthetic Lot Timeline(lot.start_time, ADR-010)이다. WM-811K에는 실제 시각이 없다.
--
-- 적용 순서가 중요하다: 테이블·MV를 모두 만든 뒤 마지막에 wafer_yield 하나만 백필한다 —
-- MV 연쇄를 따라 enriched / yield_daily / defect_pareto_daily가 자동으로 채워진다(연쇄 자체의 검증).
-- sensor_hourly_stats 백필은 MV 생성 후 sensor_events 전체를 다시 읽는다. 백필 도중 Streaming이
-- 돌고 있으면 그 사이 들어온 행이 두 번 집계되므로, 적용할 때 Generator를 멈춰 둔다(2026-11-12 적용 시 정지 상태).

-- 1) 웨이퍼별 수율
CREATE TABLE IF NOT EXISTS wafer_yield
(
    lot_code        String,
    wafer_index     UInt8,
    die_count       UInt32,
    pass_dies       UInt32,
    fail_dies       UInt32,
    failure_pattern LowCardinality(Nullable(String))
)
ENGINE = MergeTree
ORDER BY (lot_code, wafer_index);

CREATE MATERIALIZED VIEW IF NOT EXISTS wafer_yield_mv TO wafer_yield AS
SELECT
    lot_code,
    wafer_index,
    die_count,
    toUInt32(countEqual(arrayFlatten(die_grid), 1)) AS pass_dies,
    toUInt32(countEqual(arrayFlatten(die_grid), 2)) AS fail_dies,
    failure_pattern
FROM wafer_map;

-- 2) 쓰기 시점 비정규화 (architecture.md §8 방식 2). lot_dict에 없는 lot_code는 0/1970으로 들어가므로 검증 쿼리로 감시한다.
CREATE TABLE IF NOT EXISTS wafer_yield_enriched
(
    lot_code        String,
    wafer_index     UInt8,
    lot_id          UInt64,
    product_id      UInt64,
    recipe_id       UInt64,
    equipment_id    UInt64,
    lot_date        Date,
    die_count       UInt32,
    pass_dies       UInt32,
    fail_dies       UInt32,
    failure_pattern LowCardinality(Nullable(String))
)
ENGINE = MergeTree
ORDER BY (lot_date, equipment_id, lot_code, wafer_index);

CREATE MATERIALIZED VIEW IF NOT EXISTS wafer_yield_enriched_mv TO wafer_yield_enriched AS
SELECT
    lot_code,
    wafer_index,
    dictGet('lot_dict', 'lot_id', tuple(lot_code))        AS lot_id,
    dictGet('lot_dict', 'product_id', tuple(lot_code))    AS product_id,
    dictGet('lot_dict', 'recipe_id', tuple(lot_code))     AS recipe_id,
    dictGet('lot_dict', 'equipment_id', tuple(lot_code))  AS equipment_id,
    toDate(dictGet('lot_dict', 'start_time', tuple(lot_code))) AS lot_date,
    die_count,
    pass_dies,
    fail_dies,
    failure_pattern
FROM wafer_yield;

-- 3) 일별 Yield (data-model.md의 yield_daily 초안을 Die 합계 기반으로 확정)
CREATE TABLE IF NOT EXISTS yield_daily
(
    date          Date,
    product_id    UInt64,
    equipment_id  UInt64,
    wafers        UInt64,
    pass_dies     UInt64,
    fail_dies     UInt64
)
ENGINE = SummingMergeTree
ORDER BY (date, product_id, equipment_id);

CREATE MATERIALIZED VIEW IF NOT EXISTS yield_daily_mv TO yield_daily AS
SELECT
    lot_date AS date,
    product_id,
    equipment_id,
    count() AS wafers,
    sum(pass_dies) AS pass_dies,
    sum(fail_dies) AS fail_dies
FROM wafer_yield_enriched
GROUP BY date, product_id, equipment_id;

-- 4) 일별 Defect Pareto (무라벨은 '(unlabeled)' — 'none'과 구분한다)
CREATE TABLE IF NOT EXISTS defect_pareto_daily
(
    date            Date,
    product_id      UInt64,
    equipment_id    UInt64,
    failure_pattern LowCardinality(String),
    wafers          UInt64,
    pass_dies       UInt64,
    fail_dies       UInt64
)
ENGINE = SummingMergeTree
ORDER BY (date, product_id, equipment_id, failure_pattern);

CREATE MATERIALIZED VIEW IF NOT EXISTS defect_pareto_daily_mv TO defect_pareto_daily AS
SELECT
    lot_date AS date,
    product_id,
    equipment_id,
    ifNull(failure_pattern, '(unlabeled)') AS failure_pattern,
    count() AS wafers,
    sum(pass_dies) AS pass_dies,
    sum(fail_dies) AS fail_dies
FROM wafer_yield_enriched
GROUP BY date, product_id, equipment_id, failure_pattern;

-- 5) Sensor 시간별 통계 (ai-insight.md §2 "Sensor Trend": 평균·표준편차). 표준편차는 조회 시
--    sqrt(sum_sq / n - (sum / n)^2)로 계산한다.
CREATE TABLE IF NOT EXISTS sensor_hourly_stats
(
    hour          DateTime('UTC'),
    equipment_id  UInt64,
    sensor_name   LowCardinality(String),
    process_state LowCardinality(String),
    n             SimpleAggregateFunction(sum, UInt64),
    sum_value     SimpleAggregateFunction(sum, Float64),
    sum_sq_value  SimpleAggregateFunction(sum, Float64),
    min_value     SimpleAggregateFunction(min, Float64),
    max_value     SimpleAggregateFunction(max, Float64)
)
ENGINE = AggregatingMergeTree
ORDER BY (equipment_id, sensor_name, process_state, hour);

CREATE MATERIALIZED VIEW IF NOT EXISTS sensor_hourly_stats_mv TO sensor_hourly_stats AS
SELECT
    toStartOfHour(event_time) AS hour,
    equipment_id,
    sensor_name,
    process_state,
    count() AS n,
    sum(value) AS sum_value,
    sum(value * value) AS sum_sq_value,
    min(value) AS min_value,
    max(value) AS max_value
FROM sensor_events
GROUP BY hour, equipment_id, sensor_name, process_state;

-- 6) 백필 — 마지막에, 각 사슬의 맨 앞에만 넣는다.
INSERT INTO wafer_yield
SELECT
    lot_code,
    wafer_index,
    die_count,
    toUInt32(countEqual(arrayFlatten(die_grid), 1)),
    toUInt32(countEqual(arrayFlatten(die_grid), 2)),
    failure_pattern
FROM wafer_map;

INSERT INTO sensor_hourly_stats
SELECT
    toStartOfHour(event_time),
    equipment_id,
    sensor_name,
    process_state,
    count(),
    sum(value),
    sum(value * value),
    min(value),
    max(value)
FROM sensor_events
GROUP BY toStartOfHour(event_time), equipment_id, sensor_name, process_state;
