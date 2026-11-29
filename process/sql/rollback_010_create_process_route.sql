-- 010_create_process_route 롤백. 010이 만든 신규 객체만 제거한다(기존 테이블·데이터는 건드리지 않음).
-- 주의: Synthetic 공정 이력·등록부·품질 이슈 기록이 함께 사라진다. 실행 전 사용자 승인 필요(파괴적 작업).
-- ClickHouse 쪽 v2/Synthetic 수율 테이블이 synthetic_dataset의 dataset_id를 참조하므로, CH 롤백을 먼저 검토한다.
BEGIN;
DROP VIEW IF EXISTS v_lot_step_order_violation;
DROP VIEW IF EXISTS v_lot_step_equipment_overlap;
DROP TABLE IF EXISTS lot_step_history;
DROP TABLE IF EXISTS data_quality_issue;
DROP TABLE IF EXISTS synthetic_dataset;
DROP TABLE IF EXISTS route_step;
DROP TABLE IF EXISTS process_route;
DELETE FROM schema_migrations WHERE version = '010_create_process_route';
COMMIT;
