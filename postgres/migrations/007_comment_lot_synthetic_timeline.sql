-- ADR-010 §5: lot.start_time/end_time은 WM-811K의 실제 생산 시각이 아니라
-- Equipment Queue 기반으로 결정적으로 생성한 Synthetic Timeline이다.
-- 별도의 is_synthetic_timeline Boolean 컬럼(모든 행이 항상 같은 값이라 정보량이 없음) 대신
-- COMMENT로 스키마 자체에 남긴다.

COMMENT ON TABLE lot IS
  'lot_code/wafer_count는 WM-811K 실측. product_id/recipe_id/equipment_id/start_time/end_time은 ADR-010에 따라 결정적으로 생성한 Synthetic Metadata.';

COMMENT ON COLUMN lot.start_time IS
  'Synthetic timeline — WM-811K에는 실제 생산 시각이 없음. 배정된 Equipment의 Queue 안에서 lot_code 오름차순 순차 스케줄링으로 결정 (겹침 없음 보장, ADR-010 §B~§C)';

COMMENT ON COLUMN lot.end_time IS
  'Synthetic timeline — start_time + 2h 고정 (ADR-010 §C)';
