-- Wafer Yield 전체 요약 + Yield 분모 정합성 검사.
-- Yield 정의(docs/domain-model.md): (Pass Die 수) / (전체 Die 수), die_grid 값 1=Pass, 2=Fail, 0=No-die.
-- 정합성: Pass + Fail Die 수가 원본 dieSize(die_count)와 같아야 분모를 신뢰할 수 있다.
SELECT
    count()                                          AS wafers,
    uniqExact(lot_code)                              AS lots,
    sum(p)                                           AS pass_dies,
    sum(f)                                           AS fail_dies,
    countIf(p + f = die_count)                       AS wafers_die_count_consistent,
    countIf(p + f = 0)                               AS wafers_without_dies,
    countIf(p = 0 AND f > 0)                         AS wafers_zero_yield,
    sum(p) / sum(p + f)                              AS die_weighted_yield,
    avgIf(p / (p + f), p + f > 0)                    AS wafer_mean_yield,
    quantilesExactIf(0.01, 0.05, 0.25, 0.5, 0.75, 0.95)(p / (p + f), p + f > 0)
                                                     AS wafer_yield_quantiles
FROM
(
    SELECT
        lot_code,
        die_count,
        countEqual(arrayFlatten(die_grid), 1) AS p,   -- Pass Die
        countEqual(arrayFlatten(die_grid), 2) AS f    -- Fail Die
    FROM wafer_map
)
