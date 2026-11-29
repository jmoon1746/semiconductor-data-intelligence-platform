-- docs/data-dictionary.md 기준 (SSOT). WM-811K 실측 근거는 docs/domain-model.md 참고.
-- die_grid 값은 {0,1,2}뿐(0=No-die, 1=Pass, 2=Fail), Grid 크기는 Wafer마다 다름 — 전부 실측 확인.
-- failure_pattern: 원본 무라벨 표현(numpy [0,0] sentinel)은 Historical Loader가 적재 시 NULL로 변환한다.
CREATE TABLE IF NOT EXISTS wafer_map
(
    lot_code        String,
    wafer_index     UInt8,
    wafer_id        String,
    die_grid        Array(Array(UInt8)),
    die_count       UInt32,
    failure_pattern LowCardinality(Nullable(String)),
    loaded_at       DateTime DEFAULT now()
) ENGINE = MergeTree
ORDER BY (lot_code, wafer_index);
