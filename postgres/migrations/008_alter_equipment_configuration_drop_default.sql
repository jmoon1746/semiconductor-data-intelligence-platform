-- ADR-010 §D: equipment_configuration.effective_from도 recipe.valid_from과 같은 이유로
-- DEFAULT now()를 제거한다 — Equipment install_date와 같은 2024년 Synthetic 시점이어야 하며,
-- Factory Metadata Generator가 명시적으로 채운다(실제 현재 시각과 섞이지 않도록).
ALTER TABLE equipment_configuration ALTER COLUMN effective_from DROP DEFAULT;

COMMENT ON COLUMN equipment_configuration.effective_from IS
  'Synthetic timeline — Equipment install_date와 같은 2024년대 값, Generator가 명시적으로 계산 (DEFAULT now() 미사용 이유는 ADR-010 §D)';
