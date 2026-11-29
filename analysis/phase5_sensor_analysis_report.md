# Phase 5 센서 분석 — 이상 징후 탐지 평가와 센서 ↔ Yield 음성 대조군

자동 생성 — `python3 analytics/sensor_analysis.py`(읽기 전용). 탐지 SQL: `analytics/queries/007_sensor_anomaly_hours.sql`.

## 1. 탐지 방법

- 입력: `sensor_hourly_stats` MV(Processing 상태)만. Raw 이벤트와 정답 파일은 탐지에 쓰지 않는다.
- (장비, 센서)별 시간 점수 52,722개를 직전 168시간 기준으로 계산했다(쿼리 0.15초).
- 이상 시간: |z_mean| ≥ 5(평균 이동) 또는 sd_ratio ≥ 2.5(변동 증가).
  3시간 이상 이어지면(끊김 ≤ 2시간 허용) 구간으로 본다. 임계값은 정답을 보기 전에 정했다.

## 2. 정답 대비 평가

| 시나리오 | 유형 | 탐지 | 탐지 종류 | 탐지 지연(시간) | 겹친 구간 |
|---|---|---|---|---|---|
| S1_ETCH02_pressure_drift | gradual_drift | 예 | mean_shift | 2.0 | 1 |
| S2_DEPO01_temperature_step | step_shift | 예 | mean_shift | 1.0 | 1 |
| S3_CMP03_torque_variance | variance_increase | 예 | variance_increase | 2.0 | 1 |

- 재현율(시나리오 기준): 3/3. 정답과 겹치지 않는 탐지 구간(오탐): **0개** (탐지 구간 총 3개).

| 장비 | 센서 | 종류 | 시작 | 끝 | 이상 시간 | 최대 점수 | 방향 |
|---|---|---|---|---|---|---|---|
| CMP-03 | spindle_torque | variance_increase | 01-24 14:00 | 01-25 17:00 | 23 | 3.9 | n/a |
| DEPO-01 | chamber_temperature | mean_shift | 01-18 01:00 | 01-18 06:00 | 4 | 6.9 | up |
| ETCH-02 | chamber_pressure | mean_shift | 01-10 08:00 | 01-11 02:00 | 18 | 8.8 | up |

## 3. 센서 ↔ Yield 음성 대조군 (ADR-011 D-1)

주입 구간과 시간이 겹친 Lot과 나머지 1월 Lot의 실제 WM-811K Lot Yield를 비교했다(Lot 단위 평균, 부트스트랩 2,000회, seed 고정).

| 시나리오 | 대상 장비 구간 안/밖 Lot | 단순 차이(대상 장비) [95%] | 같은 구간 다른 장비 차이 | **이중차분** [95%] | 0 포함 |
|---|---|---|---|---|---|
| S1_ETCH02_pressure_drift | 42 / 330 | +4.39%p [+2.06, +6.72] | +3.84%p | **+0.55%p** [-1.94, +3.01] | 예 |
| S2_DEPO01_temperature_step | 19 / 353 | +5.03%p [+2.09, +7.76] | +3.09%p | **+1.94%p** [-1.33, +5.11] | 예 |
| S3_CMP03_torque_variance | 15 / 357 | -3.95%p [-10.26, +0.42] | -4.78%p | **+0.84%p** [-5.52, +5.84] | 예 |

- 처음에는 대상 장비만 비교(단순 차이)했는데 S1·S2에서 95% 구간이 0을 포함하지 않았다(+4~5%p).
  같은 시간 구간의 **주입이 없던 다른 장비들**도 비슷한 차이를 보였다. 따라서 이는 주입 효과가 아니라 시간 교란이다.
  원인은 Synthetic 시간축과 원본 lot_code 순서의 상관(r = 0.32)이며, 원본 Yield는 lot_code 구간마다 다르다.
- 그래서 다른 장비의 같은 구간 차이를 빼는 **이중차분**을 기본 지표로 쓴다.
- 해석: 센서 이상은 실제 Yield를 바꾸지 않도록 설계됐다(ADR-010·ADR-011 D-1). 이중차분의 95% 구간이 0을 포함하면 그 설계와 일치한다.
- 따라서 이 데이터로는 "센서 이상이 수율을 떨어뜨렸다"는 주장을 할 수 없다. AI Insight도 그 연결을 근거 없이 만들면 안 된다.
- 함의(Phase 4·5 Analytics 전반): Synthetic Lot 날짜 기준의 Yield Trend에는 lot_code 순서 효과가 섞여 있다. 날짜별 Yield 변화를 공정 변화로 해석하면 안 된다.
