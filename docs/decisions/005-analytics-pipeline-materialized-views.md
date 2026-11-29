# ADR-005: ClickHouse Materialized View를 Analytics Layer로 채택한 이유

- **Status:** Accepted
- **Date:** 2026-08-08
- **Deciders:** Project author

## 배경

스코프가 재정의된 Architecture([ADR-003](003-analytics-platform-scope.md))는 Kafka와 실제로 조회 가능한 Analytics 사이에 명시적인 "Analytics Pipeline" 단계를 둡니다. 이 단계는 구체적인 구현 방식이 필요합니다: Raw Kafka Sensor Event가 어떻게 AI Insight Layer와 Dashboard가 실제로 읽는 집계(`yield_daily`, Defect Pareto, Sensor Trend)로 바뀌는가?

여기서 판단 기준은 "Stream Processing 기술을 얼마나 갖췄는가"가 아닙니다. 이 프로젝트의 핵심 목적은 Streaming Framework 자체를 구현하는 것이 아니라 **Analytics, AI Insight, Engineering Decision Support**입니다 (→ [ADR-003](003-analytics-platform-scope.md)). Analytics Pipeline 구현 방식을 고를 때도 이 우선순위를 그대로 따라야 합니다.

## 결정

Analytics Layer의 기본 구현으로 **ClickHouse Materialized View**를 채택합니다. 전체 흐름은 다음과 같습니다.

```
Synthetic Sensor Generator
  → Kafka
  → Consumer
  → ClickHouse Raw Event Table (sensor_events)
  → Materialized View
  → Analytics Table (yield_daily, defect Pareto, sensor rolling trend)
  → AI Insight Generator
  → Insight 저장 (PostgreSQL ai_insight)
  → Grafana 조회
```

**Materialized View의 역할을 명확히 함:** Materialized View는 Kafka Consumer를 대체하는 것이 아닙니다. Consumer는 여전히 Raw Sensor Event를 ClickHouse Raw Event Table에 씁니다(필요하면 PostgreSQL Metadata로 보강). Materialized View의 역할은 그 Raw Event를 **분석 가능한 형태로 집계/변환하는 Analytics Layer**입니다 — "저장"과 "분석"은 서로 다른 단계이고, "분석"이 실제로 일어나는 지점이 Materialized View입니다.

**AI Insight와의 관계:** Analytics Layer는 AI가 Raw Event를 직접 분석하지 않도록 막는 **신뢰 가능한 중간 계층**입니다. AI Insight Generator는 Raw Sensor Event가 아니라 검증된 Aggregation Result — Yield, Defect, Equipment Statistics, Sensor Trend — 를 입력으로 사용합니다(→ [`ai-insight.md`](../ai-insight.md) §2). 즉 Analytics Layer는 AI Insight Layer가 근거로 삼을 **Evidence 기반 데이터를 생성하는 계층**입니다. 이 계층이 부실하면 AI Insight의 근거 인용(§Evidence Display, [ADR-004](004-ai-insight-decision-support-not-automation.md))도 성립하지 않습니다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| 전용 Stream Processor(ksqlDB, Flink, Spark Structured Streaming)로 ClickHouse에 도달하기 전에 Windowed Aggregate를 In-flight로 계산 | 이 프로젝트의 핵심 목적(Analytics/AI Insight/Decision Support)에 비추어보면, 별도 Stream Processor를 배우고 운영하는 것 자체가 목적이 되어버립니다. 현재 요구사항에는 Stateful Processing, Complex Window Processing, Stream Join, CEP처럼 전용 Stream Processor가 필요한 지점이 없습니다. 복잡성·학습 범위·운영 부담 모든 면에서 지금 필요한 것보다 큰 투자입니다. |
| 스케줄 기반으로 전체 집계 쿼리를 재실행 (Cron Job) | Materialized View의 점진적 갱신보다 낭비가 많고 반영이 늦습니다. [ADR-002](002-historical-data-load-not-recurring-batch.md)가 이미 기각한 것과 같은 종류의 불필요한 Scheduled Job 복잡성을 다시 끌어들입니다. |
| Consumer Application 코드 안에서 집계 계산 후 ClickHouse에 쓰기 | 분석 로직을 조회 가능한 SQL이 아니라 명령형 코드에 묻어버려서, 감사하거나 바꾸기 어려워지고 ClickHouse의 점진적 유지 보장을 활용하지 못합니다. ClickHouse가 이미 잘하는 것을 애플리케이션에서 다시 구현하는 셈입니다. |

## 설계 원칙

Analytics Layer는 **복잡성보다 정확성, 설명 가능성, 검증 가능성을 우선**합니다. Materialized View 정의는 검사 가능한 SQL로 남아 있고(`analytics/`), AI Insight와 Dashboard가 정확히 무엇을 근거로 삼는지 항상 추적할 수 있습니다. 이 원칙이 아래 Future Expansion 판단 기준이기도 합니다 — 새 기술을 들이는 이유가 "복잡한 걸 더 잘 다루기 위해서"가 아니라 "현재 방식이 정확성/설명 가능성/검증 가능성을 더 이상 만족시키지 못하기 때문"이어야 합니다.

## Trade-off

- **Positive:** 최소한의 신규 인프라 — ClickHouse 하나가 저장과 점진적 Analytics를 모두 처리하며, 이미 정당화된 구성 요소(PostgreSQL, ClickHouse, Kafka, Grafana)를 벗어나지 않습니다.
- **Positive:** Analytics 로직이 코드가 아니라 검사 가능한 SQL(`analytics/`의 Materialized View 정의)로 존재해서, Consumer 코드에 로직이 묻혀 있는 경우보다 설명하고 바꾸기 쉽습니다.
- **Negative / accepted risk:** Materialized-view 유지 비용(쓰기 증폭, View 정의가 이미 데이터가 쌓인 뒤 바뀔 때의 Backfill/Replay 복잡성)이 아직 측정되지 않았습니다. Streaming 쓰기 부하에서 실제 병목으로 드러나면 이 결정을 실측 숫자로 재검토해야 합니다.
- **Negative / accepted risk:** Kafka 재전송(At-least-once 시맨틱, `roadmap.md` Phase 3)에 대한 정합성은 명시적으로 처리하지 않으면 Materialized View에서 중복 집계될 수 있습니다 — `architecture.md` §10에서 추적 중인 열린 리스크이며, 이 ADR이 아직 해결한 것은 아닙니다.

## Future Expansion

지금은 Materialized View로 충분하지만, 다음과 같은 요구사항이 **실제로** 생기면 별도 Stream Processor 도입을 검토할 수 있습니다.

- Stateful Processing
- Complex Window Processing
- Stream Join
- CEP (Complex Event Processing)
- 복잡한 Event Correlation

그때는 Apache Flink, Spark Structured Streaming 등을 비교 검토합니다. **현재 프로젝트에는 이런 요구사항이 실제로 없으므로 지금 도입하지 않습니다** — [ADR-002](002-historical-data-load-not-recurring-batch.md)가 Airflow에 대해 취한 것과 같은 원칙입니다: 구체적인 필요가 생기기 전에 인프라를 먼저 들이지 않습니다.
