-- Phase 5b Synthetic 수율 영향 계층 (ADR-015). 실제 wafer_map / wafer_yield / MV 계층은 읽기만 한다 — 신규 객체만 만든다.
--
--   process/synthetic_yield.py ─▶ synthetic_yield_scenario (시나리오 정의·seed·명세)
--                              ─▶ synthetic_yield_effect   (웨이퍼 × 원인별 추가 Fail Die, 행마다 is_synthetic=1)
--   wafer_yield × scenario ⟕ effect ─▶ wafer_yield_scenario (VIEW: 시나리오별 Synthetic Pass'/Fail')
--
-- 불변식(검증 쿼리로 감시): 0 ≤ extra ≤ pass_dies, pass' + fail' = pass + fail(유효 Die 수 보존).
-- 이 계층의 수율 변화는 설계된 인과(Synthetic)다. 실제 FAB 수율이나 WM-811K에서 관찰된 관계가 아니다.
-- 롤백: process/sql/rollback_006_synthetic_yield.sql

CREATE TABLE IF NOT EXISTS synthetic_yield_scenario
(
    scenario_id        String,
    scenario_kind      LowCardinality(String),
    parent_scenario_id String DEFAULT '',
    yield_dataset_id   UInt32,
    route_dataset_id   UInt32,
    sensor_dataset_id  UInt32,
    seed               UInt64,
    generator_version  String,
    spec_json          String,
    effect_rows        UInt64,
    content_hash       String,
    is_synthetic       UInt8 DEFAULT 1,
    created_at         DateTime64(3, 'UTC') DEFAULT now64(3),
    CONSTRAINT scenario_is_synthetic CHECK is_synthetic = 1,
    CONSTRAINT scenario_kind_values CHECK scenario_kind IN ('baseline', 'anomaly', 'mitigation', 'sensitivity')
)
ENGINE = MergeTree
ORDER BY scenario_id;

CREATE TABLE IF NOT EXISTS synthetic_yield_effect
(
    scenario_id        String,
    lot_code           String,
    wafer_index        UInt8,
    lot_id             UInt64,
    cause_id           LowCardinality(String),
    effect_model       LowCardinality(String),
    equipment_id       UInt64,
    step_seq           UInt8,
    step_code          LowCardinality(String),
    step_start         DateTime('UTC'),
    effect_window_start DateTime('UTC'),
    effect_window_end  DateTime('UTC'),
    intensity          Float64,
    loss_rate          Float64,
    pass_dies_before   UInt32,
    extra_fail_dies    UInt32,
    is_synthetic       UInt8 DEFAULT 1,
    CONSTRAINT effect_is_synthetic CHECK is_synthetic = 1,
    CONSTRAINT effect_bounded CHECK extra_fail_dies <= pass_dies_before,
    CONSTRAINT effect_loss_rate CHECK loss_rate >= 0 AND loss_rate <= 1
)
ENGINE = MergeTree
ORDER BY (scenario_id, lot_code, wafer_index, cause_id, step_seq);

-- 모든 시나리오 × 모든 웨이퍼. 영향이 없는 웨이퍼는 실제 값 그대로(synthetic_extra_fail = 0).
-- 여러 원인이 한 웨이퍼에 겹쳐도 합계를 pass_dies로 자른다(생성기도 같은 규칙으로 배분 — 이중 방어).
CREATE VIEW IF NOT EXISTS wafer_yield_scenario AS
SELECT
    s.scenario_id                                        AS scenario_id,
    s.scenario_kind                                      AS scenario_kind,
    w.lot_code                                           AS lot_code,
    w.wafer_index                                        AS wafer_index,
    w.pass_dies                                          AS real_pass_dies,
    w.fail_dies                                          AS real_fail_dies,
    least(ifNull(e.extra, 0), w.pass_dies)               AS synthetic_extra_fail,
    w.pass_dies - least(ifNull(e.extra, 0), w.pass_dies) AS scenario_pass_dies,
    w.fail_dies + least(ifNull(e.extra, 0), w.pass_dies) AS scenario_fail_dies,
    1                                                    AS is_synthetic
FROM wafer_yield AS w
CROSS JOIN (SELECT scenario_id, scenario_kind FROM synthetic_yield_scenario) AS s
LEFT JOIN
(
    SELECT scenario_id, lot_code, wafer_index, sum(extra_fail_dies) AS extra
    FROM synthetic_yield_effect
    GROUP BY scenario_id, lot_code, wafer_index
) AS e ON e.scenario_id = s.scenario_id AND e.lot_code = w.lot_code AND e.wafer_index = w.wafer_index;
