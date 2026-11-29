# Phase 5 AI Insight 평가 — 주입한 이상 징후 대비 (2026-11-12)

roadmap Phase 5 Exit 조건 "주입된 Synthetic 이상 징후를 (수동 검토 기준으로) 정확히 짚어내는 Candidate Cause와 근거 링크가 담긴 End-to-end AI Insight 레코드"에 대한 평가다.

## 무엇을 실행했나

- 명령: `python3 insight/generate_insight.py --start 2025-01-08 --end 2025-02-01 --provider offline`
  → `ai_insight.insight_id = 1`.
- Provider: **`offline-rule-v1` — LLM이 아니다.**
  - 탐지된 sensor_anomaly 근거 하나당 Candidate 하나를 결정적으로 만든다.
  - Claude Provider(`claude-opus-5-5`)는 구현과 단위 테스트까지 마쳤다. 유료 API 호출과 SDK 설치 승인 전이라 실행하지 않았다.
- 입력: 근거 27개.
  - sensor_anomaly 3개
  - 장비별 fleet-adjusted Yield 21개
  - 전사 Defect Pareto 상위 3개
- Generator는 정답 파일(`analysis/sensor_scenarios/phase3_2025_01_ground_truth.json`)을 읽지 않는다. 아래 대조는 사람이 했다.

## 정답 대비

| 정답 시나리오 | Candidate | 근거 링크 | confidence | 판정 |
|---|---|---|---|---|
| S1 ETCH-02 chamber_pressure 점진 Drift(+20%, 01-10 06:00~01-13 18:00) | "Possible contributing factor: chamber_pressure mean shift on ETCH-02 during 01-10 08:00~01-11 02:00" | E-SA-001(peak \|z\| 8.8), E-YF-ETCH-02 | medium | **맞음.** 장비·센서·방향 일치, 시작 2시간 지연. 구간은 실제(84h)보다 짧다(18h) |
| S2 DEPO-01 chamber_temperature Step(+3%, 01-18 00:00~01-19 13:00) | "... chamber_temperature mean shift on DEPO-01 during 01-18 01:00~06:00" | E-SA-002(peak \|z\| 6.9), E-YF-DEPO-01 | medium | **맞음.** 시작 1시간 지연. 구간은 실제(37h)보다 훨씬 짧다(5h) |
| S3 CMP-03 spindle_torque 변동 ×4(01-24 12:00~01-25 18:00) | "... spindle_torque variance increase on CMP-03 during 01-24 14:00~01-25 17:00" | E-SA-003(peak sd_ratio 3.9), E-YF-CMP-03 | medium | **맞음.** 종류(variance)까지 일치 |

- 정답 외 Candidate: **0개**. 근거 검증·용어 Lint에서 폐기된 Candidate: 0개.
- confidence가 모두 `medium`인 것은 의도된 결과다.
  - 같은 장비의 fleet-adjusted Yield가 떨어지지 않았다(+0.17~+0.67%p). 그래서 "독립 신호 2종"(high) 조건을 만족하지 않는다.
  - 센서 주입이 실제 Yield를 바꾸지 않는다는 설계(ADR-011 D-1)와 일치한다.
  - 음성 대조군 이중차분에서도 차이가 없었다(`phase5_sensor_analysis_report.md`).

## 한계 (그대로 남긴다)

1. **LLM 평가가 아니다.**
   - 이번 결과는 Analytics(탐지) → 근거 → 검증 → 저장 → Grafana 경로가 정답을 짚는다는 것을 보인다.
   - LLM이 같은 Context에서 근거 없는 주장을 만들지 않는지, 요약이 유용한지는 Claude Provider를 실행해야 평가할 수 있다(승인 대기).
2. 탐지 구간이 실제 이상 기간보다 짧다. 후행 7일 기준선이 이상 값을 흡수하기 때문이다.
   기간 추정이 중요해지면 기준선 동결(이상 구간 동안 갱신 중지)을 검토한다.
3. 시나리오는 3개뿐이고, 모두 Generator 작성자가 만들었다. 탐지 임계값(|z| ≥ 5, sd_ratio ≥ 2.5)은 정답을 보기 전에 정했다. 그래도 같은 사람이 시나리오와 탐지를 함께 설계했다는 한계가 있다.
4. Yield-only 하락(같은 장비의 센서 이상 없이 fleet-adjusted −2%p 이상, 이번 구간 2대)은 offline Provider가 Candidate로 만들지 않는다. 요약문에 수만 언급한다.
