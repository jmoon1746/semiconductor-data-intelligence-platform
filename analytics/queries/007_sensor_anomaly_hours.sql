-- 시간별 센서 이상 점수 (Phase 5 AI Insight 입력, ai-insight.md §2 "Sensor Trend / 이상 징후 플래그").
-- 입력은 Analytics 계층(sensor_hourly_stats MV)뿐이다 — Raw sensor_events와 정답 파일을 읽지 않는다.
--
-- 각 (장비, 센서)의 Processing 상태 시간 평균·시간 내 표준편차를, 직전 168시간(7일)의 같은 값들과 비교한다.
--   z_mean   = (이번 시간 평균 − 기준 평균) / 기준 시간평균들의 표준편차   → 평균 이동(Drift, Step)
--   sd_ratio = 이번 시간 내 표준편차 / 기준 시간내 표준편차 평균       → 변동 증가(Variance)
-- 기준 구간이 72시간 미만인 초기 시간은 점수를 내지 않는다(base_hours).
WITH hourly AS
(
    SELECT
        equipment_id,
        sensor_name,
        hour,
        sum(n) AS samples,
        sum(sum_value) / sum(n) AS mean_value,
        sqrt(greatest(sum(sum_sq_value) / sum(n) - pow(sum(sum_value) / sum(n), 2), 0)) AS sd_value
    FROM sensor_hourly_stats
    WHERE process_state = 'processing'
    GROUP BY equipment_id, sensor_name, hour
    HAVING samples >= 30
),
scored AS
(
    SELECT
        *,
        avg(mean_value) OVER w       AS base_mean,
        stddevPop(mean_value) OVER w AS base_sd_of_mean,
        avg(sd_value) OVER w         AS base_sd,
        count() OVER w               AS base_hours
    FROM hourly
    WINDOW w AS (PARTITION BY equipment_id, sensor_name ORDER BY hour ROWS BETWEEN 168 PRECEDING AND 1 PRECEDING)
)
SELECT
    dictGet('equipment_dict', 'equipment_code', equipment_id) AS equipment_code,
    sensor_name,
    hour,
    samples,
    mean_value,
    sd_value,
    base_mean,
    (mean_value - base_mean) / nullIf(base_sd_of_mean, 0) AS z_mean,
    sd_value / nullIf(base_sd, 0) AS sd_ratio
FROM scored
WHERE base_hours >= 72
ORDER BY equipment_code, sensor_name, hour
