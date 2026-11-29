-- Phase 5b Synthetic Process Route (ADR-014) + Synthetic 데이터셋 버전 등록부 + 데이터 품질 이슈 기록.
--
-- 비파괴 원칙: 신규 테이블·뷰만 만든다. 기존 테이블(lot, equipment, recipe ...)의 열·데이터는 바꾸지 않는다.
-- 롤백 절차: process/sql/rollback_010_create_process_route.sql (신규 객체만 DROP + schema_migrations 행 삭제).
--
-- 모든 행은 Synthetic이다. WM-811K에는 공정 이력이 없으며, 여기의 Route·단계 시간·장비 배정은 시뮬레이션 가정이다.

CREATE TABLE IF NOT EXISTS process_route (
    route_id      BIGSERIAL PRIMARY KEY,
    route_code    TEXT NOT NULL,
    route_version INTEGER NOT NULL CHECK (route_version > 0),
    description   TEXT NOT NULL,
    is_synthetic  BOOLEAN NOT NULL DEFAULT true CHECK (is_synthetic),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (route_code, route_version)
);

-- (route_id, step_seq)만 유일 — 같은 step_code / equipment_type의 반복을 허용한다(ADR-014 결정 2).
CREATE TABLE IF NOT EXISTS route_step (
    route_id           BIGINT NOT NULL REFERENCES process_route(route_id),
    step_seq           INTEGER NOT NULL CHECK (step_seq > 0),
    step_code          TEXT NOT NULL,
    equipment_type     TEXT NOT NULL,
    nominal_minutes    INTEGER NOT NULL CHECK (nominal_minutes BETWEEN 1 AND 600),
    transfer_minutes   INTEGER NOT NULL DEFAULT 5 CHECK (transfer_minutes >= 0),
    nominal_parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (route_id, step_seq)
);

CREATE TABLE IF NOT EXISTS synthetic_dataset (
    dataset_id        BIGSERIAL PRIMARY KEY,
    dataset_code      TEXT NOT NULL,
    dataset_version   INTEGER NOT NULL CHECK (dataset_version > 0),
    kind              TEXT NOT NULL CHECK (kind IN ('lot_step_history', 'sensor_events', 'synthetic_yield')),
    storage_location  TEXT NOT NULL,
    generator         TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    seed              BIGINT,
    route_id          BIGINT REFERENCES process_route(route_id),
    parameters        JSONB NOT NULL DEFAULT '{}'::jsonb,
    row_count         BIGINT CHECK (row_count IS NULL OR row_count >= 0),
    status            TEXT NOT NULL DEFAULT 'generating'
                      CHECK (status IN ('generating', 'complete', 'failed', 'superseded')),
    is_synthetic      BOOLEAN NOT NULL DEFAULT true CHECK (is_synthetic),
    notes             TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_code, dataset_version)
);

CREATE TABLE IF NOT EXISTS lot_step_history (
    dataset_id       BIGINT NOT NULL REFERENCES synthetic_dataset(dataset_id),
    lot_id           BIGINT NOT NULL REFERENCES lot(lot_id),
    step_seq         INTEGER NOT NULL,
    route_id         BIGINT NOT NULL,
    equipment_id     BIGINT NOT NULL REFERENCES equipment(equipment_id),
    recipe_id        BIGINT NOT NULL REFERENCES recipe(recipe_id),
    queue_entered_at TIMESTAMPTZ NOT NULL,
    start_time       TIMESTAMPTZ NOT NULL,
    end_time         TIMESTAMPTZ NOT NULL,
    pinned_from_v1   BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (dataset_id, lot_id, step_seq),
    FOREIGN KEY (route_id, step_seq) REFERENCES route_step(route_id, step_seq),
    CONSTRAINT lot_step_history_time_order CHECK (queue_entered_at <= start_time AND start_time < end_time)
);

CREATE INDEX IF NOT EXISTS idx_lot_step_history_equipment_time
    ON lot_step_history (dataset_id, equipment_id, start_time);

CREATE TABLE IF NOT EXISTS data_quality_issue (
    issue_id          BIGSERIAL PRIMARY KEY,
    issue_code        TEXT NOT NULL UNIQUE,
    dataset_id        BIGINT REFERENCES synthetic_dataset(dataset_id),
    category          TEXT NOT NULL CHECK (category IN ('missing_data', 'duplicate', 'late_arrival', 'invalid_value', 'other')),
    severity          TEXT NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
    affected_start    TIMESTAMPTZ,
    affected_end      TIMESTAMPTZ,
    affected_rows     BIGINT CHECK (affected_rows IS NULL OR affected_rows >= 0),
    description       TEXT NOT NULL,
    evidence          TEXT,
    resolution_status TEXT NOT NULL DEFAULT 'open'
                      CHECK (resolution_status IN ('open', 'accepted_known_gap', 'resolved')),
    detected_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT data_quality_issue_window_order
        CHECK (affected_start IS NULL OR affected_end IS NULL OR affected_end >= affected_start)
);

-- 검증 뷰 1: 같은 데이터셋·같은 장비에서 처리 시간이 겹치는 단계(0행이어야 정상).
CREATE OR REPLACE VIEW v_lot_step_equipment_overlap AS
SELECT dataset_id, equipment_id, prev_lot_id, prev_step_seq, prev_end_time,
       lot_id, step_seq, start_time
FROM (
    SELECT dataset_id, equipment_id, lot_id, step_seq, start_time,
           lag(lot_id)   OVER w AS prev_lot_id,
           lag(step_seq) OVER w AS prev_step_seq,
           max(end_time) OVER (PARTITION BY dataset_id, equipment_id ORDER BY start_time, lot_id, step_seq
                               ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_end_time
    FROM lot_step_history
    WINDOW w AS (PARTITION BY dataset_id, equipment_id ORDER BY start_time, lot_id, step_seq)
) s
WHERE prev_end_time > start_time;

-- 검증 뷰 2: 단계 순서·시간 역전, 장비 Type 불일치, Route 혼용, 누락 단계(0행이어야 정상).
CREATE OR REPLACE VIEW v_lot_step_order_violation AS
WITH h AS (
    SELECT h.*, e.equipment_type AS actual_type, rs.equipment_type AS expected_type,
           lag(h.end_time) OVER (PARTITION BY h.dataset_id, h.lot_id ORDER BY h.step_seq) AS prev_end_time,
           lag(h.step_seq) OVER (PARTITION BY h.dataset_id, h.lot_id ORDER BY h.step_seq) AS prev_step_seq
    FROM lot_step_history h
    JOIN equipment e ON e.equipment_id = h.equipment_id
    JOIN route_step rs ON rs.route_id = h.route_id AND rs.step_seq = h.step_seq
)
SELECT dataset_id, lot_id, step_seq, 'starts_before_previous_step_ends' AS violation,
       format('start=%s prev_end=%s', start_time, prev_end_time) AS detail
FROM h WHERE prev_end_time IS NOT NULL AND start_time < prev_end_time
UNION ALL
SELECT dataset_id, lot_id, step_seq, 'equipment_type_mismatch',
       format('expected=%s actual=%s', expected_type, actual_type)
FROM h WHERE actual_type <> expected_type
UNION ALL
SELECT dataset_id, lot_id, step_seq, 'step_seq_gap',
       format('prev_step_seq=%s', prev_step_seq)
FROM h WHERE prev_step_seq IS NOT NULL AND step_seq <> prev_step_seq + 1
UNION ALL
SELECT g.dataset_id, g.lot_id, NULL::integer, 'incomplete_or_mixed_route',
       format('routes=%s steps=%s expected=%s', g.n_routes, g.n_steps, g.expected_steps)
FROM (
    SELECT h.dataset_id, h.lot_id, count(DISTINCT h.route_id) AS n_routes, count(*) AS n_steps,
           max(h.step_seq) AS max_seq, min(h.step_seq) AS min_seq,
           (SELECT count(*) FROM route_step rs WHERE rs.route_id = min(h.route_id)) AS expected_steps
    FROM lot_step_history h
    GROUP BY h.dataset_id, h.lot_id
) g
WHERE g.n_routes <> 1 OR g.n_steps <> g.expected_steps OR g.min_seq <> 1;

COMMENT ON TABLE process_route IS 'Synthetic 공정 Route(ADR-014). 실제 FAB 공정 순서가 아닌 시뮬레이션용 단순화 경로.';
COMMENT ON TABLE route_step IS 'Route 단계. (route_id, step_seq)만 유일 — 같은 공정의 반복 허용. 순서 변경은 새 route_version으로.';
COMMENT ON TABLE synthetic_dataset IS 'Synthetic 데이터 생성 단위 등록부(버전·생성기·seed·파라미터). v1/v2 구분의 근거.';
COMMENT ON TABLE lot_step_history IS 'Synthetic Lot 단계별 공정 이력(ADR-014). WM-811K 원천에는 없는 정보 — 사실로 제시 금지.';
COMMENT ON COLUMN lot_step_history.pinned_from_v1 IS 'true = lot.equipment_id(v1 단일 장비)와 Type이 같은 단계라 그 장비로 고정됨.';
COMMENT ON TABLE data_quality_issue IS '알려진 데이터 품질 이슈. 숨기거나 몰래 복구하지 않고 기록한다.';
COMMENT ON VIEW v_lot_step_equipment_overlap IS '불변식: 0행. 같은 장비의 처리 시간 겹침.';
COMMENT ON VIEW v_lot_step_order_violation IS '불변식: 0행. 단계 시간 역전·Type 불일치·단계 누락/Route 혼용.';
