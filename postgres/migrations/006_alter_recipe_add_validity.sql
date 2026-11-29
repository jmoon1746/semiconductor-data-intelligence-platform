-- ADR-010 §D: Recipe 유효 기간을 별도 이력 테이블 없이 valid_from/valid_to로 관리.
-- valid_from에 DEFAULT now()를 쓰지 않는다 — 이 값은 실제 현재 시각이 아니라 2025년
-- Synthetic Timeline 값이어야 하며, Factory Metadata Generator가 Equipment Queue
-- 스케줄링 결과로부터 명시적으로 계산해서 채운다. recipe 테이블은 아직 비어 있으므로
-- (Metadata Schema만 적용된 상태) NOT NULL을 바로 걸어도 기존 데이터 문제가 없다.
ALTER TABLE recipe ADD COLUMN valid_from TIMESTAMPTZ NOT NULL;
ALTER TABLE recipe ADD COLUMN valid_to   TIMESTAMPTZ;  -- NULL = 현재 유효

COMMENT ON COLUMN recipe.valid_from IS
  'Synthetic timeline — 2025년 Lot 시간축 기준으로 Generator가 명시적으로 계산한 값 (실제 현재 시각 아님, DEFAULT now() 미사용 이유는 ADR-010 §D)';
COMMENT ON COLUMN recipe.valid_to IS
  'Synthetic timeline — NULL이면 현재도 유효. v1의 valid_to = v2의 valid_from';
