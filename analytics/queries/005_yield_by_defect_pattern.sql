-- Failure Pattern별 웨이퍼 수와 Die 합계. 무라벨(NULL, 약 78.7%)은 '(unlabeled)'로 따로 둔다.
-- 초과 손실 Pareto(기준선 = 'none' 웨이퍼의 Fail률)는 이 결과로 Python에서 계산한다
-- (analytics/yield_analysis.py: compute_excess_loss_pareto).
SELECT
    ifNull(failure_pattern, '(unlabeled)')            AS pattern,
    count()                                           AS wafers,
    sum(p)                                            AS pass_dies,
    sum(f)                                            AS fail_dies,
    avg(p / (p + f))                                  AS wafer_mean_yield,
    quantileExact(0.5)(p / (p + f))                   AS wafer_median_yield
FROM
(
    SELECT
        failure_pattern,
        countEqual(arrayFlatten(die_grid), 1) AS p,   -- Pass Die
        countEqual(arrayFlatten(die_grid), 2) AS f    -- Fail Die
    FROM wafer_map
)
WHERE p + f > 0
GROUP BY pattern
ORDER BY wafers DESC
