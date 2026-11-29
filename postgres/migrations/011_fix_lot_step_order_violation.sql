-- 010의 검증 뷰 v_lot_step_order_violation 보강 (Phase 5b 독립 리뷰 A, 2026-11-12: R1-F1, R1-F2).
-- 데이터·테이블은 바꾸지 않는다. 뷰 정의만 교체한다(출력 열 동일). 롤백: process/sql/rollback_011_fix_lot_step_order_violation.sql
--
-- 보강 내용:
--   1) 단계 시간 역전 판정을 start_time이 아니라 queue_entered_at 기준으로 한다.
--      (Lot은 이전 단계가 끝나기 전에 다음 단계 대기열에 들어갈 수 없다. Python validate()와 같은 규칙)
--   2) before_release: 첫 단계 대기 진입이 lot.start_time(투입 시각)보다 이르면 위반.
--   3) lot_missing_from_dataset: Route 이력 데이터셋은 모든 Lot을 포함해야 한다(ADR-014). 이력이 한 행도 없는
--      Lot은 기존 뷰에서 보이지 않았다.
CREATE OR REPLACE VIEW v_lot_step_order_violation AS
WITH h AS (
    SELECT h.*, e.equipment_type AS actual_type, rs.equipment_type AS expected_type,
           lag(h.end_time) OVER (PARTITION BY h.dataset_id, h.lot_id ORDER BY h.step_seq) AS prev_end_time,
           lag(h.step_seq) OVER (PARTITION BY h.dataset_id, h.lot_id ORDER BY h.step_seq) AS prev_step_seq,
           min(h.step_seq) OVER (PARTITION BY h.dataset_id, h.lot_id) AS first_step_seq
    FROM lot_step_history h
    JOIN equipment e ON e.equipment_id = h.equipment_id
    JOIN route_step rs ON rs.route_id = h.route_id AND rs.step_seq = h.step_seq
)
SELECT dataset_id, lot_id, step_seq, 'starts_before_previous_step_ends' AS violation,
       format('queue=%s start=%s prev_end=%s', queue_entered_at, start_time, prev_end_time) AS detail
FROM h WHERE prev_end_time IS NOT NULL AND queue_entered_at < prev_end_time
UNION ALL
SELECT h.dataset_id, h.lot_id, h.step_seq, 'before_release',
       format('queue=%s release=%s', h.queue_entered_at, l.start_time)
FROM h JOIN lot l ON l.lot_id = h.lot_id
WHERE h.step_seq = h.first_step_seq AND h.queue_entered_at < l.start_time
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
WHERE g.n_routes <> 1 OR g.n_steps <> g.expected_steps OR g.min_seq <> 1
UNION ALL
SELECT d.dataset_id, l.lot_id, NULL::integer, 'lot_missing_from_dataset',
       format('lot_code=%s', l.lot_code)
FROM synthetic_dataset d
CROSS JOIN lot l
WHERE d.kind = 'lot_step_history'
  AND d.status IN ('generating', 'complete')
  AND NOT EXISTS (SELECT 1 FROM lot_step_history x WHERE x.dataset_id = d.dataset_id AND x.lot_id = l.lot_id);

COMMENT ON VIEW v_lot_step_order_violation IS
    '불변식: 0행. 대기 진입이 이전 단계 종료보다 이름·투입 전 대기·Type 불일치·단계 누락/Route 혼용·데이터셋에 없는 Lot (011 보강).';
