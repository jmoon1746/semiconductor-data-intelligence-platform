-- docs/data-dictionary.md 기준 (SSOT).
-- lot_code는 WM-811K의 실제 lotName을 그대로 쓴다(예: "lot1", "lot2", 실측: 46,293개 고유값).
-- product_id/recipe_id/equipment_id는 WM-811K에 없는 정보라 Historical Loader가 적재 시점에 Synthetic 배정한다.
-- start_time/end_time도 WM-811K에 날짜 정보가 전혀 없어(실측 확인) Synthetic 값이다.
CREATE TABLE IF NOT EXISTS lot (
    lot_id          BIGSERIAL PRIMARY KEY,
    lot_code        TEXT NOT NULL UNIQUE,
    product_id      BIGINT NOT NULL REFERENCES product(product_id),
    recipe_id       BIGINT NOT NULL REFERENCES recipe(recipe_id),
    equipment_id    BIGINT NOT NULL REFERENCES equipment(equipment_id),
    wafer_count     INT NOT NULL,
    start_time      TIMESTAMPTZ NOT NULL,
    end_time        TIMESTAMPTZ,
    status          TEXT NOT NULL DEFAULT 'completed'
);

CREATE INDEX IF NOT EXISTS idx_lot_equipment_time ON lot (equipment_id, start_time);
CREATE INDEX IF NOT EXISTS idx_lot_product ON lot (product_id);
