-- docs/data-dictionary.md 기준 (SSOT).
CREATE TABLE IF NOT EXISTS equipment (
    equipment_id    BIGSERIAL PRIMARY KEY,
    equipment_code  TEXT NOT NULL UNIQUE,
    equipment_type  TEXT NOT NULL,
    line_id         TEXT,
    install_date    DATE,
    status          TEXT NOT NULL DEFAULT 'active'
);
