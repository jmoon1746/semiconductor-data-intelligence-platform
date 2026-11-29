-- Yield 하위 Lot (웨이퍼 5장 이상만 — 1~4장 Lot은 표본이 작아 순위가 불안정하다).
-- dominant_pattern: Lot 안 라벨된 웨이퍼 중 가장 많은 Failure Pattern('none' 포함, 무라벨 제외).
SELECT
    lot_code,
    count()                                      AS wafers,
    sum(pass_dies) / sum(pass_dies + fail_dies)  AS lot_yield,
    countIf(failure_pattern IS NOT NULL)         AS labeled_wafers,
    topKIf(1)(failure_pattern, failure_pattern IS NOT NULL)[1] AS dominant_pattern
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
HAVING wafers >= 5
ORDER BY lot_yield ASC, lot_code ASC
LIMIT 20
