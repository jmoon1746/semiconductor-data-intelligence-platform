-- docs/data-dictionary.md 기준 (SSOT). WM-811K에 Product 정보가 없어 전부 Synthetic.
CREATE TABLE IF NOT EXISTS product (
    product_id      BIGSERIAL PRIMARY KEY,
    product_code    TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    category        TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
