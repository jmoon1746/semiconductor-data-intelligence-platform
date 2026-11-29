-- 011_fix_lot_step_order_violation 롤백: 뷰를 010 정의로 되돌린다(데이터 변경 없음). 실행 전 사용자 승인.
BEGIN;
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
DELETE FROM schema_migrations WHERE version = '011_fix_lot_step_order_violation';
COMMIT;
