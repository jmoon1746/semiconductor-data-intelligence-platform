-- docs/data-dictionary.md 기준 (SSOT).
CREATE TABLE IF NOT EXISTS recipe (
    recipe_id       BIGSERIAL PRIMARY KEY,
    product_id      BIGINT NOT NULL REFERENCES product(product_id),
    recipe_code     TEXT NOT NULL,
    version         INT NOT NULL DEFAULT 1,
    parameters      JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (recipe_code, version)
);
