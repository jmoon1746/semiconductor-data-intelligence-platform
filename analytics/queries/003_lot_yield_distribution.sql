-- Lot Yield 분포. Lot Yield = Lot 안 전체 Pass Die / 전체 Die (Die 가중).
-- 웨이퍼 수가 적은 Lot은 Yield가 극단값으로 튀기 쉬우므로 wafers 열을 함께 남긴다.
SELECT
    count()                                                    AS lots,
    quantilesExact(0.05, 0.5, 0.95)(wafers)                    AS wafers_per_lot_quantiles,
    countIf(wafers >= 5)                                       AS lots_with_5plus_wafers,
    quantilesExact(0.01, 0.05, 0.25, 0.5, 0.75, 0.95)(lot_yield) AS lot_yield_quantiles,
    quantilesExactIf(0.01, 0.05, 0.25, 0.5, 0.75, 0.95)(lot_yield, wafers >= 5) AS lot_yield_quantiles_5plus,
    countIf(labeled_wafers > 0)                                AS lots_with_any_label,
    countIf(lot_yield = 0)                                     AS lots_zero_yield
FROM
(
    SELECT
        lot_code,
        count()                                 AS wafers,
        sum(pass_dies) / sum(pass_dies + fail_dies) AS lot_yield,
        countIf(failure_pattern IS NOT NULL)    AS labeled_wafers
    FROM
    (
        SELECT
            lot_code,
            failure_pattern,
            countEqual(arrayFlatten(die_grid), 1) AS pass_dies,
            countEqual(arrayFlatten(die_grid), 2) AS fail_dies
        FROM wafer_map
    )
    GROUP BY lot_code
)
