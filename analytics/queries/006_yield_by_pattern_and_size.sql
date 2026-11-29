-- Failure Pattern × Die 수 구간별 Die 합계 — 초과 손실 Pareto의 층화(stratified) 기준선용.
-- 'none' 웨이퍼의 Fail률은 Die 수(제품 크기)에 따라 크게 다르다(작은 칩일수록 높음).
-- 결함 Pattern마다 Die 수 분포가 달라서, 전체 기준선 하나로 비교하면 Die 수가 큰 Pattern의
-- 초과 손실이 과소평가된다. 그래서 같은 구간 안에서만 'none'과 비교한다.
-- 구간 경계는 분포를 고르게 나누려는 단순 경계값이다(공정 사양 아님).
SELECT
    ifNull(failure_pattern, '(unlabeled)') AS pattern,
    multiIf(p + f < 500, '1_lt500',
            p + f < 1500, '2_500_1500',
            p + f < 3000, '3_1500_3000',
            '4_ge3000')                    AS size_band,
    count()                                AS wafers,
    sum(p)                                 AS pass_dies,
    sum(f)                                 AS fail_dies
FROM
(
    SELECT
        failure_pattern,
        countEqual(arrayFlatten(die_grid), 1) AS p,   -- Pass Die
        countEqual(arrayFlatten(die_grid), 2) AS f    -- Fail Die
    FROM wafer_map
)
WHERE p + f > 0
GROUP BY pattern, size_band
ORDER BY pattern, size_band
