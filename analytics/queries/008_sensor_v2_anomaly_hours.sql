-- 센서 v2(Route 단계 기반, ADR-014) 시간별 이상 점수. 007과 같은 규칙, 입력만 sensor_hourly_stats_v2(dataset_id 지정).
-- 기준 구간은 직전 7일(경과 시간)이다. 정답 파일과 Raw 이벤트를 읽지 않는다. v2는 단계가 10~15분이라 한 시간의 Processing 표본 수가 v1보다 적다 → samples >= 20.
WITH hourly AS
(
    SELECT
        equipment_id,
        sensor_name,
        hour,
        toUInt32(hour) AS hour_s,
        sum(n) AS samples,
        sum(sum_value) / sum(n) AS mean_value,
        sqrt(greatest(sum(sum_sq_value) / sum(n) - pow(sum(sum_value) / sum(n), 2), 0)) AS sd_value
    FROM sensor_hourly_stats_v2
    WHERE process_state = 'processing' AND dataset_id = {dataset_id:UInt32}
    GROUP BY equipment_id, sensor_name, hour
    HAVING samples >= 20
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
    -- 경과 시간 기준 7일(604,800초). ROWS 168은 표본 부족 시간이 빠지면 7일보다 길어진다(독립 리뷰 C R1-F3).
    WINDOW w AS (PARTITION BY equipment_id, sensor_name ORDER BY hour_s RANGE BETWEEN 604800 PRECEDING AND 1 PRECEDING)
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
