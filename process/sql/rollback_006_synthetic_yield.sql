-- 006_synthetic_yield 롤백(ClickHouse). 006이 만든 Synthetic 객체만 제거한다. wafer_map / wafer_yield는 건드리지 않는다.
-- 주의: Synthetic 시나리오·영향 데이터가 사라진다. 실행 전 사용자 승인 필요(파괴적 작업).
DROP VIEW IF EXISTS wafer_yield_scenario;
DROP TABLE IF EXISTS synthetic_yield_effect;
DROP TABLE IF EXISTS synthetic_yield_scenario;
ALTER TABLE schema_migrations DELETE WHERE version = '006_synthetic_yield';
