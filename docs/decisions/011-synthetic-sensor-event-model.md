# ADR-011: Synthetic Sensor Event Model과 Equipment Queue 연결 규칙

- **Status:** Proposed — 구현·실측 완료(2026-11-12), §결정 7의 **D-1·D-2는 사용자 확인 대기**
- **Date:** 2026-10-18(v2 설계 보고서, 프로토타입 `streaming/sensor_generator_prototype.py`) → 2026-11-12(v3, 전 장비 확장·Kafka 연동·구현)
- **Deciders:** Project author (AI 제안·구현, 사용자 확인 대기)

## 배경

roadmap Phase 3의 "다음 Phase 시작점"은 Kafka 구현 전에 세 가지를 먼저 정하라고 했다.

1. Sensor Event Model
2. Equipment Queue(ADR-010)와의 연결 규칙
3. Failure Pattern과의 관계

2026-10-18에 ETCH-01 한 대, Lot 10개로 v2 설계를 검증하는 프로토타입을 만들었다(미커밋). 그 결과는 다음과 같다.

- 목표값 기준 수렴(tolerance 역산)과 Lot 경계 연속성을 검증했다.
- 주입한 Drift 구간의 샘플 수가 기대값과 정확히 일치했다(`analysis/sensor_scenarios/etch01_prototype_evaluation.json`).

이번 v3는 그 설계를 21대 전체로 넓히고, Kafka를 거쳐 ClickHouse에 쌓는 실제 Generator로 만든다.

## 결정

1. **Sensor 집합 — 장비 Type별 고정.** Equipment Type 7종 × 3대(ADR-010). 센서는 Type마다 2~4개다.
   - `chamber_pressure`와 `chamber_temperature`의 목표값은 `equipment_configuration`의 실제 값(`chamber_pressure_target`, `process_temp_c`)을 쓴다.
   - 압력이 "N/A"인 Type(Photolithography, Wafer Handler)은 압력 센서를 두지 않는다.
   - Type 고유 센서(`rf_power`, `gas_flow`, `spindle_torque` 등)의 목표값은 **설계 가정**이며, 코드에 출처를 표시한다.
2. **Equipment Queue 연결 — Lot 처리 중에만 이벤트 발생.**
   - 이벤트는 장비가 Lot을 처리하는 `lot.start_time ~ end_time`(120분) 동안에만 생긴다. 모든 이벤트에 `lot_id`가 붙는다.
   - 유휴 시간(최대 47%)에는 이벤트를 내지 않는다. Idle 이벤트는 분석 가치에 비해 양만 늘린다.
   - 상태는 Stabilization 10분 → Processing 100분 → Shutdown 10분이다(프로토타입과 같음). `process_state` 열로 구분한다.
3. **값 모델.**
   - 목표값으로의 지수 접근(프로토타입의 tolerance 역산 τ 그대로)에 AR(1) 잡음을 더한다. 잡음 크기는 목표값의 상대 비율이다. 단위가 서로 다른 Type(mTorr ~ 760 Torr)을 같은 규칙으로 다루기 위해서다.
   - 난수는 `(equipment, sensor, lot_code)`로 결정적으로 시드한다. 같은 Lot을 몇 번 다시 만들어도 같은 값이 나오고, 생성 순서·병렬화와 무관하다.
   - **프로토타입과 다른 점:** Lot 사이 상태 전달(이전 Lot 종료값 → 다음 Lot 시작값)을 하지 않는다. 각 Lot은 유휴 기준값에서 시작한다. 유휴 이벤트를 내지 않으므로 경계 연속성은 관측되지 않는다. 대신 Lot 단위 독립 재생성이 단순해진다.
4. **이상 징후 주입 — 시나리오 파일이 정답(ground truth).**
   - `streaming/scenarios/*.json`에 장비·센서·시작·Ramp/Hold/Recovery·크기(목표값 대비 상대 편차)를 선언한다.
   - Generator는 그 값만 더한다. 같은 내용이 `analysis/sensor_scenarios/`에 정답으로 남는다.
   - **Failure Pattern이나 Yield는 시나리오의 입력이 아니다**(ADR-010 핵심 원칙). 주입은 시간 창과 장비만으로 정해진다.
5. **이벤트 형식.**
   - Kafka 메시지: JSON 한 줄, key는 `equipment_code`. 같은 장비의 이벤트는 같은 Partition으로 가서 순서가 보장된다.
   - 필드: `event_id`(결정적 해시), `event_time`, `equipment_id`, `lot_id`, `sensor_name`, `process_state`, `value`, `produced_at`(벽시계, 지연 측정용).
6. **생성 범위.**
   - 기본 백필은 2025-01(7,812 Lot, 21대)이고, 이벤트 간격은 60초다.
   - Lot당 120 시점 × 센서 2~4개로 약 300만 건이다.
   - 전체 기간(46,293 Lot)도 같은 명령으로 생성할 수 있다. 다만 콘솔 Producer 경로로는 수십 분이 걸려 기본값에서 제외했다.
7. **사용자 확인이 필요한 결정**

   **D-1 Yield와의 연결**
   - WM-811K의 Yield·Failure Pattern은 실제 데이터이고, Lot ↔ Equipment 배정은 Failure와 독립이다(ADR-010).
   - 그래서 주입한 센서 이상은 **실제 Yield를 바꾸지 않는다.** Phase 5의 "센서 이상 ↔ Yield" 상관분석은 설계상 상관이 없어야 하는 **음성 대조군(negative control)**이 된다.
   - ADR-010의 "원인을 먼저 주입하고 결과가 거기서 나오게 한다"를 문자 그대로 구현하려면, 실제 Yield 위에 Synthetic Yield 영향 계층을 따로 두어야 한다. 이번에는 **하지 않았다**(실데이터 보존 우선).

   **D-2 Producer 구현**
   - Python Kafka 클라이언트가 설치돼 있지 않다. 패키지 설치는 승인 대상이다.
   - 그래서 Kafka 컨테이너에 내장된 `kafka-console-producer.sh`에 표준입력으로 넘기는 Sink를 쓴다. Generator는 Sink 인터페이스로 분리돼 있다.
   - 승인되면 `confluent-kafka` 기반 Sink로 바꾸는 것이 운영형 구성이다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| Etcher 4센서를 모든 Type에 똑같이 적용 | 장비 Type별 Configuration(실데이터)과 맞지 않는다. Photolithography의 압력은 "N/A"다 |
| 유휴 시간에도 Idle 이벤트 발생 | 이벤트 수가 약 1.9배로 늘지만 Analytics(Lot·Processing 구간)에는 쓰이지 않는다. 필요해지면 `process_state='idle'`로 추가할 수 있다 |
| Failure Pattern이 있는 Lot에 센서 이상을 주입 | ADR-010 위반(Label Leakage)이다. 그러면 Phase 5 평가가 "정답을 보고 만든 신호를 다시 찾는" 순환이 된다 |
| 절대 시각 기반 잡음(프로토타입 v2) | 정확하지만 21대 × 수백만 시점에서 메모이즈 비용이 크다. Lot 단위 시드로도 결정성·순서 무관성이 유지된다 |
| ClickHouse에 직접 INSERT(Kafka 없음) | architecture.md §5의 Replay/Decoupling 근거와 roadmap Phase 3 범위를 따른다. 반론은 ADR-001에 기록돼 있다 |

## Trade-off

- **Positive:**
  - 실데이터(Configuration 목표값, Lot Timeline)에 묶인 Synthetic Telemetry다.
  - 정답 시나리오가 있어 Phase 5 AI Insight를 객관적으로 평가할 수 있다.
  - 결정적 재생성이 가능하다.
- **Negative / accepted risk:**
  - Type 고유 센서의 목표값·잡음은 설계 가정이고, 실제 공정 사양이 아니다.
  - D-1 때문에 "센서 이상 → 수율 하락" 서사는 이 데이터로 보여줄 수 없다.
  - 콘솔 Producer 경로(D-2)는 처리량과 오류 처리가 클라이언트 라이브러리보다 약하다.
- **Follow-up:** ADR-013(전달 시맨틱), Phase 4 `sensor_hourly_stats` MV, Phase 5 평가 기준.

## 재검토 시점

- D-1·D-2에 대한 사용자 결정이 나올 때.
- 실제 장비 사양(목표값·변동 폭)을 근거로 쓸 수 있게 될 때.
- 전체 기간 백필이나 실시간 스트리밍이 필요해져 콘솔 Producer가 병목으로 측정될 때.
