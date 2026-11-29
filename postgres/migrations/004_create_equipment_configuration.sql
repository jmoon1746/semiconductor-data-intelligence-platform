-- docs/data-dictionary.md 기준 (SSOT). SCD Type 2 방식 이력 관리.
CREATE TABLE IF NOT EXISTS equipment_configuration (
    config_id       BIGSERIAL PRIMARY KEY,
    equipment_id    BIGINT NOT NULL REFERENCES equipment(equipment_id),
    config_key      TEXT NOT NULL,
    config_value    TEXT NOT NULL,
    effective_from  TIMESTAMPTZ NOT NULL DEFAULT now(),
    effective_to    TIMESTAMPTZ
);
