# Architecture

Status: **v0.4 — 구현 반영(2026-11-12).** §1~§9의 구조는 Historical Load, Streaming, Analytics, AI Insight(규칙 기반 Provider), Dashboard까지 실제로 구현·검증됐다. Phase 5b의 Synthetic 공정 Route와 수율 영향 계층은 §11에 있다. 무엇이 어디까지 검증됐는지는 `roadmap.md`를 함께 본다. 구조가 바뀌면 이 문서를 조용히 고치지 않고 `decisions/`에 ADR을 남긴다.

## 0. 이 시스템은 무엇이고, 무엇이 아닌가

이 시스템의 목적은 **저장된 데이터를 Analytics, Insight, Engineering Decision Support로 바꾸는 것**입니다 — 데이터를 모으는 것도, Alert/Monitoring도 아닙니다. 두 데이터 소스는 오직 이 목적을 위한 재료로만 존재합니다: 1회성 Historical Dataset과 Synthetic Streaming Generator. 둘 다 "제품 그 자체"가 아닙니다. Real-time Alert System을 왜 명시적으로 스코프에서 제외했는지를 포함한 전체 스코프 결정은 [ADR-003](decisions/003-analytics-platform-scope.md)을 참고하세요.

## 1. 개요

```mermaid
flowchart LR
    subgraph "Historical Load (one-time)"
        WM[WM-811K Dataset] --> PL[Historical Loader]
    end
    subgraph Streaming
        SG[Synthetic Sensor Generator] --> KF[Kafka]
        KF --> AP[Analytics Pipeline]
    end
    PL --> CH[(ClickHouse)]
    AP --> CH
    PG[(PostgreSQL<br/>Equipment/Product/Recipe/Lot/Config)]
    CH --> AN[Analytics<br/>materialized views]
    AN --> AI[AI Insight<br/>Decision Support Layer]
    AN --> GF[Dashboard - Grafana]
    AI --> GF
    PG --> AN
    AP -. lookup metadata .-> PG
```

- **Historical Load**: WM-811K wafer map(정적 학술 데이터셋) → Historical Loader → ClickHouse, **1회성** Seed Load로 실행. 반복/스케줄 작업이 아닙니다 (→ [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md)).
- **Streaming 경로**: Synthetic Generator가 Fab 장비 센서를 시뮬레이션해 연속적인 Telemetry를 발생 → Kafka → Analytics Pipeline → ClickHouse. 이 경로는 Streaming/Event-Processing 아키텍처를 보여주기 위한 것이지, 실시간 "데이터 수집" 자체를 증명하려는 게 아닙니다 (§5 참고).
- **Metadata**: Equipment, Product, Recipe, Lot, Configuration은 PostgreSQL에 정규화되고 관계적으로 제약된 데이터로 존재합니다. 이 중 Lot만 WM-811K의 실제 `lotName`에 뿌리를 두고, 나머지는 WM-811K에 없는 정보라 Synthetic하게 생성됩니다 — 어떤 정보가 실존하고 어떤 정보가 Synthetic인지는 [`domain-model.md`](domain-model.md)에서 실제 데이터셋 조사를 근거로 정리했습니다.
- **Analytics**: ClickHouse Materialized View가 Historical + Streaming 원본 데이터를 나머지 시스템이 실제로 소비하는 집계(Yield Trend, Defect Pareto, Equipment/Sensor Trend)로 변환합니다. §6 참고.
- **AI Insight**: 원본 이벤트가 아니라 Analytics 결과를 읽어 엔지니어가 읽을 수 있는 요약과 Candidate Root Cause를 만듭니다. 전체 설계는 [`ai-insight.md`](ai-insight.md)에 있습니다. 이 계층은 **Decision Support Layer입니다 — 데이터를 저장하지 않고, 자율적으로 행동하지도 않습니다** (→ [ADR-004](decisions/004-ai-insight-decision-support-not-automation.md)).
- **Dashboard**: Grafana가 Analytics(Yield Trend, Defect Trend, Equipment Trend, Sensor Trend, Top Defect Pattern)와 AI Summary panel을 렌더링합니다. Alert/Alarm 화면이 아닙니다 — §5, ADR-003 참고.

## 2. Historical Load와 Streaming을 아키텍처적으로 분리한 이유

Master/Config 데이터는 거의 변하지 않고 항상 일관되어야 하며(Lot 레코드가 존재하지 않는 참조를 가지면 안 됨), Sensor/Event 데이터는 계속 발생하고 사후에 절대 수정되지 않으며, WM-811K는 정적인 Historical Snapshot으로서 어떤 스케줄도 없이 한 번만 적재되는 Seed/Reference 데이터입니다. 이 셋을 "그냥 한 데이터베이스에, 같은 방식으로 적재되는 row들"로 모델링하면 Event Stream을 과도하게 정규화해 Ingest 처리량을 죽이거나, Historical Seed 데이터를 실제와 다른 것(Live Feed)처럼 오도하게 됩니다. Historical Load, Streaming Ingestion, Metadata를 서로 다른 관심사로 명확히 분리해두는 것이, 이 프로젝트가 다이어그램 박스가 아니라 정직한 근거로 설계를 방어할 수 있게 해줍니다 (→ [`performance.md`](performance.md)).

## 3. Metadata에 PostgreSQL을 쓰는 이유

- Equipment/Product/Recipe/Lot/Configuration은 저용량, 고무결성, 관계로 연결된 전형적인 OLTP 형태의 엔티티입니다.
- 기존 PostgreSQL/EDB 운영 경험(인덱싱, 통계, Query Planning)을 제대로 된 데이터 모델링 역량으로 확장합니다.
- ACID 보장이 실제로 중요합니다: 존재하지 않는 Recipe를 참조하는 Lot은 지저분한 데이터가 아니라 정합성 버그입니다.

## 4. Event/Analytics 데이터에 ClickHouse를 쓰는 이유

- Column-oriented storage와 Vectorized execution이 접근 패턴에 맞습니다: 넓은 Time-range scan과 집계(일별/장비별/레시피별 Yield)가 주된 패턴이고, 단일 row 조회는 드뭅니다.
- Sensor/Defect 이벤트는 Append-only이고 대용량입니다 — ClickHouse의 MergeTree 엔진은 정확히 이 Ingest 패턴을 위해 만들어졌습니다.
- 가정이 아니라 근거로 결정할 열린 질문으로 추적 중: **ClickHouse vs. TimescaleDB**. 이 프로젝트는 가정하지 않고 Benchmark로 판단할 것입니다.

## 5. Kafka를 쓰는 이유 — 그리고 무엇을 위한 것이 *아닌지*

Kafka는 **Streaming/Event-Processing 아키텍처**를 보여주기 위해 존재하며, 구체적으로는 Raw Sensor Ingestion을 그것을 처리하는 Analytics Pipeline 로직으로부터 Decoupling하기 위한 것입니다. 이 Decoupling은 이 프로젝트처럼 작은 Topology에서도 실질적인 이득이 있습니다: Analytics Pipeline의 로직(무엇을 집계할지, 무엇을 이상 징후로 볼지)은 시간이 지나며 진화할 수 있고, Kafka가 일정 기간 이벤트를 보관하기 때문에 Sensor Generator를 건드리거나 이력을 잃지 않고도 **새로운 Analytics 로직으로 Replay**할 수 있습니다.

Kafka가 여기서 명시적으로 **아닌** 것:
- 그 자체로 목적이 되는 실시간 "데이터 수집"의 근거가 아닙니다 — 데이터 수집은 이 프로젝트의 본질이 아닙니다 (§0 참고).
- Alert/Notification 시스템의 기반이 아닙니다 — 그렇게 되면 프로젝트가 Operations/Monitoring 쪽으로 끌려가는데, 이는 스코프 밖입니다 (→ [ADR-003](decisions/003-analytics-platform-scope.md)).

**이 프로젝트가 명시적으로 답할 수 있어야 하는 솔직한 반론:** Generator 1개 → Analytics Pipeline 1개 → Sink 1개인 Topology만 놓고 보면, ClickHouse에 바로 쓰고 거기서 집계하는 것 대비 Kafka는 사실 Over-engineering이라고 볼 수 있습니다. 정당화 근거는 위의 Replay/Decoupling 속성과, 실제 Fab 규모(다수의 장비 Producer)에서 의미 있는 패턴을 보여준다는 것이지, 이 정확한 Topology가 반드시 이를 요구하기 때문은 아닙니다. 이 사실은 숨기지 않고 [ADR-001](decisions/001-core-tech-stack.md)에 기록되어 있습니다.

## 6. Analytics Pipeline

"Analytics Pipeline"은 Kafka와 조회 가능한 Analytics 사이의 단계이며, 기본적으로 별도의 Stream-processing Framework가 **아닙니다**. 현재 채택된 방식([ADR-005](decisions/005-analytics-pipeline-materialized-views.md), Status: Accepted)은 다음과 같습니다.

1. 가벼운 Kafka Consumer가 Raw Sensor Event를 ClickHouse(`sensor_events`)에 쓰고, 필요하면 PostgreSQL에서 조회한 Metadata로 보강합니다.
2. ClickHouse **Materialized View**가 새 row가 쌓일 때마다 필요한 집계(`yield_daily`, Defect Pareto, Sensor Rolling Stats)를 점진적으로 유지합니다 — "저장"이 아니라 실제 "분석"이 일어나는 지점이 여기입니다.
3. AI Insight Layer와 Grafana Dashboard는 오직 이 Materialized View만 읽고, Raw `sensor_events`는 절대 직접 읽지 않습니다 — 속도와 예측 가능성을 위해서입니다.

**검토했던 대안:** ksqlDB, Flink 같은 전용 Stream Processor가 ClickHouse에 도달하기 전에 Windowed Aggregate를 In-flight로 계산하는 방식. 실제 요구사항 없이 정당화할 필요가 없는 스코프라고 판단해 지금은 기각했습니다 — [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md)가 Airflow를 대하는 것과 같은 논리입니다: 구체적인 필요가 생기기 전에 인프라를 먼저 추가하지 않습니다. Materialized View 유지 비용이 (가정이 아니라 측정으로) 실제 병목으로 드러나면 재검토합니다. 자세한 대안 비교와 향후 확장 조건은 [ADR-005](decisions/005-analytics-pipeline-materialized-views.md)를 참고하세요.

## 7. AI Insight / Decision Support Layer

전체 설계는 [`ai-insight.md`](ai-insight.md)에 있습니다. 요약: 주기적인 Job이 Analytics Materialized View(Yield Trend, Defect Trend, Sensor Trend)를 읽고, 구조화된 Prompt로 Claude를 호출하며, 근거에 연결된 자연어 요약 + Candidate Cause + 검증 제안을 작은 Insight 레코드로 PostgreSQL에 씁니다. Grafana는 AI Summary panel에 최신 레코드를 보여줍니다 — **Grafana는 AI를 직접 호출하지 않으며**, 이로써 Latency/Cost가 제한되고 Grafana는 순수한 시각화 계층으로 남습니다 (→ [ADR-006](decisions/006-ai-insight-generator-stored-results.md), §9 표 참고).

이것이 프로젝트에서 위험도가 가장 높고 가장 차별화되는 컴포넌트입니다: 위험은 AI가 검증되지 않은 인과 주장을 거짓 확신과 함께 말하는 것입니다. 이에 대한 완화책은 나중에 덧붙인 게 아니라 1급 설계 요소입니다 — [ADR-004](decisions/004-ai-insight-decision-support-not-automation.md)와 `ai-insight.md`를 참고하세요.

## 8. Cross-database 조회 (PostgreSQL ↔ ClickHouse)

ClickHouse의 Sensor/Yield 이벤트는 `equipment_id`, `lot_id`, `recipe_id`로 PostgreSQL을 참조합니다. 조회 시점에 Join하는 두 가지 방법:

1. **ClickHouse `PostgreSQL` table engine / Dictionary**: ClickHouse가 PostgreSQL을 직접 조회하거나 `Dictionary`로 캐시합니다.
2. **쓰기 시점에 비정규화**: Analytics Pipeline이 PostgreSQL에서 Metadata를 조회해 ClickHouse에 이미 보강된 row를 씁니다.

현재 기울어진 방향: 초기 개발 단계의 유연성을 위해 (1) — Query Latency를 측정한 뒤 재검토합니다. 이건 가정이 아니라 이 프로젝트가 Benchmark로 판단해야 할 종류의 결정입니다.

**측정 후 결정(2026-11-12) — 혼합.**
- 같은 질의(장비별 일별 Yield)에서 원본+Dictionary 657 ms, 사전 집계+Dictionary 20 ms, 쓰기 시점 비정규화 8.1 ms, 일별 Rollup 4.2 ms였다([`benchmark/2026-11-12-analytics-layer.md`](benchmark/2026-11-12-analytics-layer.md)).
- 효과의 대부분은 사전 집계에서 나왔다.
- Dashboard·AI Insight가 읽는 집계는 (2) 비정규화와 Rollup으로 하고, 탐색 쿼리는 (1) Dictionary로 한다.
- Dictionary는 서버 XML 정의(`clickhouse/dictionaries/`)이고, 자격증명은 환경변수에서 읽는다. `postgresql()` 테이블 함수는 쿼리에 자격증명이 들어가므로 쓰지 않는다.

## 9. Component 책임

| Component | 책임 | 명시적으로 책임이 아닌 것 |
|---|---|---|
| PostgreSQL | Equipment, Product, Recipe, Lot, Configuration, AI Insight 레코드 — 정규화된 구조적 데이터 | 대용량 Event 저장 |
| ClickHouse | Sensor Event, Materialized-view Analytics(Yield/Defect/Sensor 집계) | 트랜잭션 무결성, Master Data, AI 추론 |
| Kafka | Sensor Generator와 Analytics Pipeline 사이의 전송/Decoupling | 레코드 저장, Alert/Notification |
| Historical Loader | WM-811K를 ClickHouse로 1회성 적재 | Streaming Ingestion, 반복/스케줄 적재 |
| Sensor Generator | 현실적인 Synthetic Equipment Telemetry 생성 | 실제 Fab Protocol 재현 (향후 과제, roadmap 참고) |
| Analytics Pipeline | Kafka 이벤트를 ClickHouse로 소비; Materialized-view 집계 유지 | 즉흥적인 Alert, 자율 행동 |
| AI Insight Layer | Analytics를 엔지니어가 읽을 수 있는 Insight + Candidate Root Cause로 스케줄에 따라 요약 | 데이터 저장, 행동, 어떤 숫자든 그 자체로 근거가 되는 것 (항상 하위 Analytics를 인용함) |
| Grafana | Analytics Dashboard 렌더링 + 최신 AI Insight 레코드 표시 | 데이터 변환 로직, AI 직접 호출 |

## 10. 열린 리스크 / 미해결 설계 질문

숨기지 않고 그대로 추적합니다. 아키텍처적으로 의미 있는 것들:

- ClickHouse의 **Schema Evolution** 전략이 아직 결정되지 않았습니다 (대규모에서 MergeTree ALTER는 공짜가 아닙니다).
- ~~**Exactly-once vs. At-least-once**~~ → [ADR-013](decisions/013-sensor-stream-delivery-semantics.md)(Proposed)
  - At-least-once에 결정적 `event_id`로 중복을 측정한다. 장애 실측에서 유실·중복 0이었다.
  - 다만 소비 도중 Sink 재시작은 재현하지 못했다.
- **Synthetic 날짜의 교란(2026-11-12 발견):** Lot의 Synthetic 시작 시각은 원본 lot_code 순서와 상관이 있다(r = 0.32). 그래서 날짜별 Yield Trend에 데이터셋 순서 효과가 섞여 있다. 시간 구간 비교는 다른 장비의 같은 구간으로 보정(이중차분·fleet-adjusted)해야 한다.
- **Synthetic 센서와 실제 Yield는 연결돼 있지 않다:** [ADR-011](decisions/011-synthetic-sensor-event-model.md) D-1에 따라 "센서 이상 → 수율 하락" 인과는 실제 데이터로 보여줄 수 없다.
  - 그래서 Phase 5b에서 **설계된 인과**를 실제 Yield와 분리된 계층에 따로 만들었다(§11, [ADR-015](decisions/015-synthetic-yield-impact-layer.md)).
  - 이 계층의 결과는 방법론 비교이지 실제 수율 개선 근거가 아니다.
- **격리 가설의 비용 미반영:** 장비를 격리했을 때의 재배정·처리량 손실은 계산하지 않았다(§11).
- **AI Insight 신뢰성**은 `ai-insight.md`에 맡겨진 채 설계상 아직 미해결입니다: "Candidate Root Cause"의 유용성/정확성을 시간에 따라 어떻게 평가하고, 그 결과를 Prompt/설계 반복에 어떻게 반영할 것인가?
- **확장 지점이지, 현재의 결함이 아닙니다:** 반복/주기적 Batch Orchestration(Airflow)과 Real-time Alert System은 둘 다 의도적으로 미룬 것입니다 — 각각을 재검토할 트리거 조건은 [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md)와 [ADR-003](decisions/003-analytics-platform-scope.md)을 참고하세요.

## 11. Synthetic 공정 Route와 수율 영향 계층 (Phase 5b)

WM-811K에는 공정 이력이 없다. "어느 단계의 어느 장비가 수율 저하와 연관되는가"를 물으려면 공정 흐름과 인과를 직접 설계해야 한다. 이 절의 모든 것은 Synthetic이고, 실제 `wafer_map`·`wafer_yield`는 읽기만 한다.

```mermaid
flowchart LR
    LOT[(PostgreSQL lot<br/>실제 lotName + Synthetic 시각)] --> RG[Route 생성기<br/>process/generate_route.py]
    RG --> LSH[(lot_step_history<br/>6단계 × 46,293 Lot)]
    LSH --> SV2[센서 v2 Generator] --> K2[Kafka sensor-events-v2] --> SE2[(sensor_events_v2<br/>sensor_hourly_stats_v2)]
    SCN[주입 시나리오<br/>장비·센서·구간] --> SV2
    SCN --> SY[Synthetic 수율 영향<br/>process/synthetic_yield.py]
    LSH --> SY
    WY[(wafer_yield<br/>실제, 읽기 전용)] --> SY
    SY --> EFF[(synthetic_yield_effect)]
    WY --> VIEW[wafer_yield_scenario VIEW]
    EFF --> VIEW
    SE2 --> AN2[시나리오 분석<br/>analytics/route_scenario_analysis.py]
    VIEW --> AN2
```

- **Route(ADR-014):** `R-SYN-6`은 PHOTO → ETCH → DEPO → CMP → IMPL → FURN의 단순화 경로다. 실제 공정 순서가 아니다.
  - 스키마는 단계 반복과 순서 변경(새 버전)을 지원한다.
  - 배정은 결정적 FIFO이고, 검증 뷰 2개(장비 시간 겹침, 순서·Type·누락)가 0행이어야 한다.
- **센서 v2:** Route 단계마다 이벤트를 만든다. v1과 테이블·Topic·Consumer Group이 모두 분리돼 있고, v1은 보존한다.
- **수율 영향(ADR-015):** 원인 장비에서 영향 구간에 해당 단계를 처리한 Lot에 손실을 준다.
  - 손실은 별도 테이블에만 기록한다. 시나리오 뷰는 유효 Die 수를 보존하고 Pass를 늘리지 않는다.
  - 시나리오는 불변이다. 입력 스냅샷과 해시로 재생성 결과를 대조한다.
- **버전 추적:** `synthetic_dataset`이 Route 이력, 센서 v1·v2, 수율 영향의 생성기·seed·파라미터를 기록한다. 알려진 데이터 공백은 `data_quality_issue`에 남긴다.
- **분석에서 지키는 규칙:**
  - 탐지, 원인 후보 순위, 격리 규칙은 정답 파일을 보지 않는다. 평가만 정답과 대조한다.
  - 격리 시점은 이상을 실제로 확정할 수 있는 시각(이상 3시간째 집계 완료) 이후다.
  - 실제 Yield에 대한 통계적 관찰과 Synthetic 시나리오 결과는 보고서에서 절을 나눈다.
