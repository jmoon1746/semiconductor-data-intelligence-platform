-- Wafer Yield 분포(5%p 구간). bin_start=0.95는 [0.95, 1.00] (Yield 1.0 포함).
SELECT
    least(floor(yield * 20), 19) / 20 AS bin_start,
    count()                           AS wafers
FROM
(
    SELECT
        countEqual(arrayFlatten(die_grid), 1) AS pass_dies,
        countEqual(arrayFlatten(die_grid), 2) AS fail_dies,
        pass_dies / (pass_dies + fail_dies)   AS yield
    FROM wafer_map
    WHERE pass_dies + fail_dies > 0
)
GROUP BY bin_start
ORDER BY bin_start
